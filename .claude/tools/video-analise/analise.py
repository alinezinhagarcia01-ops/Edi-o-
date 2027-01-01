#!/usr/bin/env python3
"""Motor da skill /video-analise.

  analise.py preparar PASTA --eu VIDEO --cenas VIDEO   normaliza, transcreve, acha rostos e pausas
  analise.py folha    PASTA INI FIM [--fps N] [--recorte x,y,w,h]   quadros numerados da gravacao de tela
  analise.py montar   PASTA [--previa]                 le projeto.json e gera saida/
  analise.py revisar  PASTA                            quadros e conferencia tecnica do video final

Todos os tempos do projeto.json sao segundos dos arquivos ORIGINAIS (antes da aceleracao).
"""
import argparse, hashlib, json, re, subprocess, sys, wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

AQUI = Path(__file__).resolve().parent
SR = 48000


def ff(*a):
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, a)], capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"ERRO ffmpeg: {' '.join(map(str, a))}\n{r.stderr[-2000:]}")


def info(p):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(p)],
                       capture_output=True, text=True, check=True)
    j = json.loads(r.stdout)
    j["v"] = next(s for s in j["streams"] if s["codec_type"] == "video")
    j["dur"] = float(j["format"]["duration"])
    return j


def pcm(p, sr=SR, af="anull"):
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(p), "-af", af, "-ac", "1", "-ar", str(sr),
                        "-f", "f32le", "-"], capture_output=True, check=True)
    return np.frombuffer(r.stdout, np.float32).copy()


def le(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def grava(p, o):
    Path(p).write_text(json.dumps(o, ensure_ascii=False, indent=1), encoding="utf-8")


# ---------------------------------------------------------------- preparar

def normaliza(origem, destino, lado_menor):
    """30 fps constantes, SDR, quadros-chave frequentes. Celular grava em fps variavel e as vezes HDR."""
    v = info(origem)["v"]
    vf = "fps=30"
    if v.get("color_transfer") in ("arib-std-b67", "smpte2084"):
        vf += (",zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=hable:desat=0,"
               "zscale=t=bt709:m=bt709:r=tv")
    vf += f",scale='if(lt(iw,ih),min(iw,{lado_menor}),-2)':'if(lt(iw,ih),-2,min(ih,{lado_menor}))',setsar=1,format=yuv420p"
    ff("-i", origem, "-vf", vf, "-af", "aresample=async=1:first_pts=0", "-c:v", "libx264", "-preset", "veryfast",
       "-crf", 14, "-g", 15, "-c:a", "aac", "-b:a", "256k", "-ar", SR, destino)


def transcreve(args):
    arquivo, saida, threads = args
    codigo = """
import sys, json, numpy as np
from faster_whisper import WhisperModel
a = np.load(sys.argv[1]); m = WhisperModel('large-v3-turbo', device='cpu', compute_type='int8', cpu_threads=int(sys.argv[3]))
s, _ = m.transcribe(a, language='pt', word_timestamps=True, condition_on_previous_text=False, beam_size=2)
json.dump([{'ini': round(x.start,2), 'fim': round(x.end,2), 'texto': x.text.strip(),
  'palavras': [[w.word.strip(), round(w.start,2), round(w.end,2)] for w in x.words]} for x in s],
  open(sys.argv[2],'w',encoding='utf-8'), ensure_ascii=False, indent=1)
"""
    npy = saida.with_suffix(".npy")
    np.save(npy, pcm(arquivo, 16000))
    r = subprocess.run([sys.executable, "-c", codigo, str(npy), str(saida), str(threads)], capture_output=True, text=True)
    npy.unlink()
    if r.returncode:
        sys.exit("ERRO na transcricao:\n" + r.stderr[-1500:])
    saida.with_suffix(".txt").write_text(
        "\n".join(f"[{s['ini']:.2f} - {s['fim']:.2f}] {s['texto']}" for s in le(saida)), encoding="utf-8")


def acha_pausas(arquivo):
    """Pausas pela energia, com limite relativo a propria voz (funciona com ruido de fundo)."""
    a = pcm(arquivo, 16000, "highpass=f=100")
    a = a[:len(a) // 160 * 160].reshape(-1, 160)
    e = np.convolve(20 * np.log10(np.sqrt((a ** 2).mean(1)) + 1e-6), np.ones(5) / 5, "same")
    baixo = np.append(e < np.percentile(e, 80) - 13, False)
    out, ini = [], None
    for i, b in enumerate(baixo):
        if b and ini is None:
            ini = i
        elif not b and ini is not None:
            if i - ini >= 20:
                out.append([round(ini / 100, 2), round(i / 100, 2)])
            ini = None
    return out


def acha_rostos(arquivo, passo=0.5):
    import cv2
    v = info(arquivo)["v"]
    w, h = int(v["width"]), int(v["height"])
    det = cv2.FaceDetectorYN.create(str(AQUI / "modelos/yunet.onnx"), "", (w, h), 0.6)
    p = subprocess.run(["ffmpeg", "-v", "error", "-i", str(arquivo), "-vf", f"fps={1/passo}", "-f", "rawvideo",
                        "-pix_fmt", "bgr24", "-"], capture_output=True, check=True).stdout
    out = []
    for i, q in enumerate(np.frombuffer(p, np.uint8).reshape(-1, h, w, 3)):
        _, f = det.detect(q)
        if f is not None:
            x, y, fw, fh = max(f, key=lambda r: r[2] * r[3])[:4]
            out.append([round(i * passo, 2), *(int(k) for k in (x, y, fw, fh))])
    return out


def preparar(a):
    d = Path(a.pasta); t = d / "trabalho"; t.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(2) as ex:
        list(ex.map(lambda x: normaliza(*x), [(a.eu, t / "eu.mp4", 1440), (a.cenas, t / "cenas.mp4", 1440)]))
        list(ex.map(transcreve, [(t / "eu.mp4", d / "fala.json", 2), (t / "cenas.mp4", d / "cenas.json", 2)]))
    grava(d / "pausas.json", acha_pausas(t / "eu.mp4"))
    grava(d / "rostos.json", acha_rostos(t / "eu.mp4"))
    for nome in ("eu", "cenas"):
        i = info(t / f"{nome}.mp4")
        print(f"{nome}: {i['v']['width']}x{i['v']['height']}, {i['dur']:.1f}s")
        if int(i["v"]["width"]) < 1000:
            print(f"  AVISO: {nome} tem resolucao baixa; o arquivo provavelmente foi comprimido no envio.")
    print((d / "fala.txt").read_text(encoding="utf-8"))


def folha(a):
    d = Path(a.pasta)
    vf = f"fps={a.fps}"
    if a.recorte:
        x, y, w, h = a.recorte.split(",")
        vf += f",crop={w}:{h}:{x}:{y}"
    n = max(1, round((a.fim - a.ini) * a.fps)); col = min(8, n)
    vf += (f",scale=240:-2,drawtext=text='%{{pts\\:flt\\:{a.ini}}}':fontsize=22:fontcolor=yellow:box=1:boxcolor=black:x=4:y=4,"
           f"tile={col}x{-(-n // col)}")
    o = d / "trabalho" / f"folha_{a.ini:g}_{a.fim:g}.jpg"
    ff("-ss", a.ini, "-t", a.fim - a.ini, "-i", d / f"trabalho/{a.fonte}.mp4", "-vf", vf, "-frames:v", 1, o)
    print(o)


# ---------------------------------------------------------------- montar

def mescla(a, b):
    r = dict(a)
    for k, v in b.items():
        r[k] = mescla(r[k], v) if isinstance(v, dict) and isinstance(r.get(k), dict) else v
    return r


def trechos(ini, fim, cortes):
    """[ini, fim] menos os cortes."""
    out, p = [], ini
    for c0, c1 in sorted(cortes):
        if c1 <= p or c0 >= fim:
            continue
        if c0 > p:
            out.append((p, c0))
        p = max(p, c1)
    if p < fim:
        out.append((p, fim))
    return [(x, y) for x, y in out if y - x > 0.06]


def encaixa(limpo, foco, aspecto, aperto=1.0):
    """Maior recorte com a proporcao pedida dentro da area limpa. Nunca distorce."""
    x, y, w, h = limpo
    cw, ch = (w, w / aspecto) if w / aspecto <= h else (h * aspecto, h)
    cw, ch = cw / aperto, ch / aperto
    fx, fy = foco or (x + w / 2, y + h / 2)
    cx = min(max(fx - cw / 2, x), x + w - cw)
    cy = min(max(fy - ch / 2, y), y + h - ch)
    return [int(cx) // 2 * 2, int(cy) // 2 * 2, int(cw) // 2 * 2, int(ch) // 2 * 2]


class Montagem:
    def __init__(self, pasta, previa=False):
        self.d = Path(pasta); self.t = self.d / "trabalho"; self.previa = previa
        self.p = le(self.d / "projeto.json")
        self.e = mescla(le(AQUI / "estilo.json"), self.p.get("estilo", {}))
        self.vel = self.e["velocidade"]; self.fps = self.e["fps"]
        self.W, self.H = self.e["largura"], self.e["altura"]
        self.h1 = int(self.H * self.e["divisao"]) // 2 * 2
        self.rostos = le(self.d / "rostos.json")
        v = info(self.t / "eu.mp4")["v"]; self.ew, self.eh = int(v["width"]), int(v["height"])
        self.dur_cenas = info(self.t / "cenas.mp4")["dur"]
        pz = self.e["pausas"]
        auto = [[a + pz["sobra"], b - pz["sobra"]] for a, b in le(self.d / "pausas.json") if b - a >= pz["minimo"]]
        self.cortes = auto + self.p.get("cortes", [])
        self.planos, self.fala, self.sons, self.inicio_bloco = [], [], [], []
        self.linha_do_tempo()

    def q(self, seg):  # segundos de origem -> quadros na saida
        return seg / self.vel * self.fps

    def cena(self, c):
        limpo = c.get("limpo") or self.p["limpo_padrao"]
        return {**c, "limpo": limpo}

    def linha_do_tempo(self):
        pos = 0  # quadros
        for ib, b in enumerate(self.p["blocos"]):
            self.inicio_bloco.append(pos)
            if "fala" not in b:  # cena com audio proprio, sem minha voz
                for c in map(self.cena, b["cenas"]):
                    n = round(self.q(c["fim"] - c["ini"]))
                    self.planos.append(dict(bloco=ib, comp="cena", n=n, pos=pos, cena=c, cs=c["ini"]))
                    if b.get("audio", True):
                        self.sons.append((c["ini"], pos, n))
                    self.fala_cena(c, pos, n)
                    pos += n
                continue
            segs, base = [], pos
            for s0, s1 in trechos(*b["fala"], self.cortes):
                n = round(self.q(s1 - s0))
                if n:
                    segs.append((s0, pos, n)); pos += n
            self.fala += segs
            # quadros em que cada cena comeca dentro do bloco
            cenas = [self.cena(c) for c in b.get("cenas", [])]
            if b["comp"] != "eu" and not cenas:
                sys.exit(f"Bloco {ib}: composicao '{b['comp']}' precisa de cenas.")
            marcas, ini = [], base
            for i, c in enumerate(cenas):
                f = pos if i == len(cenas) - 1 else self.no_tempo(segs, c["ate"])
                if f <= ini:
                    sys.exit(f"Bloco {ib}, cena {i}: 'ate' {c.get('ate')} nao avanca no tempo.")
                usa = (f - ini) / self.fps * self.vel
                if "fim" in c and c["ini"] + usa > c["fim"] + 0.05:
                    sys.exit(f"Bloco {ib}, cena {i}: precisa de {usa:.2f}s, mas vai so de {c['ini']} a {c['fim']}.")
                if c["ini"] + usa > self.dur_cenas:
                    sys.exit(f"Bloco {ib}, cena {i}: passa do fim da gravacao de tela.")
                marcas.append((ini, f, c)); ini = f
            quebras = sorted({s[1] for s in segs} | {m[0] for m in marcas} | {pos})
            for a, z in zip(quebras, quebras[1:]):
                s = next(s for s in segs if s[1] <= a < s[1] + s[2])
                pl = dict(bloco=ib, comp=b["comp"], n=z - a, pos=a, eu=s[0] + (a - s[1]) / self.fps * self.vel,
                          de=(a - base) / (pos - base), ate=(z - base) / (pos - base), cfg=b)
                if marcas:
                    m = next(m for m in marcas if m[0] <= a < m[1])
                    pl.update(cena=m[2], cs=m[2]["ini"] + (a - m[0]) / self.fps * self.vel)
                self.planos.append(pl)
        self.total = pos

    def no_tempo(self, segs, t):
        """Segundo da minha gravacao -> quadro na saida (se caiu num corte, vai ao proximo trecho)."""
        for s0, p, n in segs:
            if t < s0 + n / self.fps * self.vel:
                return p + max(0, round(self.q(t - s0)))
        return segs[-1][1] + segs[-1][2]

    def fala_cena(self, c, pos, n):
        if c.get("legenda"):
            self.extra = getattr(self, "extra", []) + [(pos / self.fps, (pos + n) / self.fps, c["legenda"], c.get("legenda_y"))]

    # ---- imagem

    def rosto(self, t):
        """Centro x, centro y e altura do rosto no segundo t, com movimento suavizado."""
        if not hasattr(self, "_rosto"):
            r = np.array(self.rostos or [[0, self.ew * .3, self.eh * .15, self.ew * .4, self.eh * .3]], float)
            g = np.arange(0, r[-1, 0] + 1, .1); k = np.exp(-.5 * (np.arange(-25, 26) / 8) ** 2); k /= k.sum()
            suave = lambda v: np.convolve(np.pad(np.interp(g, r[:, 0], v), 25, "edge"), k, "valid")
            # na vertical, segue o ponto mais alto da vizinhanca: um movimento rapido nao corta a cabeca
            cy = r[:, 2] + r[:, 4] / 2
            cy = np.array([cy[np.abs(r[:, 0] - t) <= .8].min() for t in r[:, 0]])
            self._rosto = (g, suave(r[:, 1] + r[:, 3] / 2), suave(cy), float(np.median(r[:, 4])))
        g, x, y, h = self._rosto
        return float(np.interp(t, g, x)), float(np.interp(t, g, y)), h

    def recorte_eu(self, pl, larg, alt):
        """(largura, altura, expressao x, expressao y) do recorte, na escala final."""
        cheia = pl["comp"] == "eu"; ce = self.e["eu"]; b = pl["cfg"]
        z = b.get("zoom") or ce["zoom_cheia" if cheia else "zoom_dividida"]
        _, _, w, h = encaixa([0, 0, self.ew, self.eh], None, larg / alt, z)
        esc = larg / w; lw, lh = round(self.ew * esc / 2) * 2, round(self.eh * esc / 2) * 2
        dur = pl["n"] / self.fps; ts = np.linspace(0, dur, max(2, int(dur / .25) + 1)); xs, ys = [], []
        for t in ts:
            fx, fy, fh = self.rosto(pl["eu"] + t * self.vel)
            y = fy * esc - alt * ce["rosto_y_cheia" if cheia else "rosto_y_dividida"]
            y = min(y, (fy - fh * (.5 + ce["folga_cabeca"])) * esc)  # nunca cortar a cabeca (nem o bone)
            if b.get("foco_eu"):  # plano de detalhe: centraliza no ponto pedido, sem seguir o rosto
                fx, y = b["foco_eu"][0], b["foco_eu"][1] * esc - alt / 2
            xs.append(min(max(fx * esc - larg / 2, 0), lw - larg)); ys.append(min(max(y, 0), lh - alt))
        def expr(v):
            e = f"{v[-1]:.1f}"
            for i in range(len(ts) - 2, -1, -1):
                e = f"if(lt(t,{ts[i + 1]:.3f}),{v[i]:.1f}+{(v[i + 1] - v[i]) / (ts[i + 1] - ts[i]):.2f}*(t-{ts[i]:.3f}),{e})"
            return e if max(v) - min(v) > .5 else f"{v[0]:.0f}"
        return lw, lh, expr(xs), expr(ys)

    def plano(self, pl):
        comp, n = pl["comp"], pl["n"]; W, H = self.W, self.H
        vel = f"setpts=(PTS-STARTPTS)/{self.vel},fps={self.fps}:start_time=0,tpad=stop_mode=clone:stop=4"
        esc = "scale={}:{}:flags=lanczos"
        ent, filt = [], []
        def eu(w, h, rot):
            lw, lh, x, y = self.recorte_eu(pl, w, h)
            i = len(ent); ent.append(("eu.mp4", pl["eu"]))
            f = f"[{i}:v]{vel},{esc.format(lw, lh)},format=yuv444p,crop={w}:{h}:'{x}':'{y}':exact=1,{self.e['eu']['filtro']}"
            ap = pl["cfg"].get("aproximacao")
            if ap:  # aproximacao lenta, com interpolacao subpixel (sem tremor)
                z = f"(1/(1+{ap}*({pl['de']:.5f}+{pl['ate'] - pl['de']:.5f}*on/{n})))"
                x0, x1 = f"W*(1-{z})/2", f"W*(1+{z})/2"; y0, y1 = f"H*0.1*(1-{z})", f"H*(0.1+0.9*{z})"
                f += (f",perspective=x0='{x0}':y0='{y0}':x1='{x1}':y1='{y0}':x2='{x0}':y2='{y1}':x3='{x1}':y3='{y1}'"
                      ":interpolation=cubic:sense=source:eval=frame")
            filt.append(f + f",setsar=1,format=yuv420p[{rot}]")
        def cena(w, h, rot):
            c = pl["cena"]; x, y, cw, ch = encaixa(c["limpo"], c.get("foco"), w / h, c.get("aperto", 1))
            i = len(ent); ent.append(("cenas.mp4", pl["cs"]))
            filt.append(f"[{i}:v]{vel},{self.e['cena']['filtro_antes']},crop={cw}:{ch}:{x}:{y},{esc.format(w, h)},"
                        f"{self.e['cena']['filtro_depois']},setsar=1,format=yuv420p[{rot}]")
        if comp == "eu":
            eu(W, H, "v")
        elif comp == "cena":
            cena(W, H, "v")
        elif comp == "dividida":
            cena(W, self.h1, "a"); eu(W, H - self.h1, "b"); sb = self.e["legenda"].get("sombra_dividida", 0)  # degrade escuro atras da legenda da emenda
            filt.append("[a]" + (",".join(f"drawbox=x=0:y={self.h1 - sb + k}:w=iw:h=8:color=black@{min(.9, 1.6 * k / sb):.2f}:t=fill"
                                          for k in range(0, sb, 8)) or "null") + "[as];[as][b]vstack[v]")
        else:
            sys.exit(f"Composicao desconhecida: {comp}")
        chave = json.dumps([ent, filt, n, self.previa]) + "".join(str((self.t / f).stat().st_mtime_ns) for f, _ in ent)
        o = self.t / "planos" / (hashlib.sha1(chave.encode()).hexdigest()[:16] + ".mp4")
        if not o.exists():
            tmp = o.with_suffix(".tmp.mp4")
            ff(*[k for f, s in ent for k in ("-ss", f"{max(0, s):.4f}", "-t", f"{n / self.fps * self.vel + .5:.3f}", "-i", self.t / f)],
               "-filter_complex_threads", 1, "-filter_complex", ";".join(filt), "-map", "[v]", "-an", "-frames:v", n, "-c:v", "libx264",
               "-preset", "ultrafast", "-crf", 24 if self.previa else 10, "-threads", 2, "-r", self.fps,
               "-video_track_timescale", 15360, tmp)
            tmp.rename(o)
        return o

    # ---- audio

    def audio(self):
        def trata(nome, af, lufs):
            ch = hashlib.sha1(f"{af}{lufs}{self.vel}{(self.t / nome).stat().st_mtime_ns}".encode()).hexdigest()[:12]
            c = self.t / f"som_{ch}.npy"
            if not c.exists():
                np.save(c, pcm(self.t / nome, SR, f"{af},atempo={self.vel}"))
            return np.load(c), lufs
        voz, lv = trata("eu.mp4", self.e["audio"]["voz"], self.e["audio"]["voz_lufs"])
        som, lc = trata("cenas.mp4", self.e["audio"]["cena"], self.e["audio"]["cena_lufs"])
        passo = SR // self.fps
        trilha_v = np.zeros(self.total * passo, np.float32); trilha_c = trilha_v.copy()
        def poe(dst, src, s0, pos, n):
            i = int(s0 / self.vel * SR); x = src[i:i + n * passo].copy()
            f = min(int(.008 * SR), len(x) // 2); r = np.linspace(0, 1, f)
            x[:f] *= r; x[len(x) - f:] *= r[::-1]
            dst[pos * passo:pos * passo + len(x)] += x
        for s in self.fala:
            poe(trilha_v, voz, *s)
        # cada cena com som e nivelada sozinha, para uma cena baixa nao sumir ao lado de outra alta
        for s in self.sons:
            poe(trilha_c, som, *s)
            a, z = s[1] * passo, (s[1] + s[2]) * passo
            trilha_c[a:z] *= self.ganho(trilha_c[a:z], lc)
        trilha_v *= self.ganho(trilha_v, lv)
        w = self.t / "mix.wav"; self.wav(w, trilha_v + trilha_c)
        r = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(w), "-af", f"loudnorm=I={self.e['audio']['final_lufs']}:TP=-1.5:LRA=9:print_format=json",
                            "-f", "null", "-"], capture_output=True, text=True).stderr
        m = json.loads(r[r.rindex("{"):r.rindex("}") + 1])
        return w, (f"loudnorm=I={self.e['audio']['final_lufs']}:TP=-1.5:LRA=9:measured_I={m['input_i']}:measured_TP={m['input_tp']}:"
                   f"measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true,aresample={SR}")

    def ganho(self, x, alvo):
        w = self.t / "medir.wav"; self.wav(w, x)
        r = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(w), "-af", "apad=pad_dur=1,ebur128", "-f", "null", "-"], capture_output=True, text=True).stderr
        i = float(re.findall(r"I:\s+(-?[\d.]+|-inf) LUFS", r)[-1])
        return 10 ** (min(alvo - i, 20) / 20) if i > -60 else 1.0

    @staticmethod
    def wav(p, x):
        with wave.open(str(p), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
            w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())

    # ---- texto

    def palavras(self):
        corr = self.p.get("correcoes", {}); out = []
        for s in le(self.d / "fala.json"):
            for t, a, b in s["palavras"]:
                t = corr.get(f"{t}@{a:.2f}", corr.get(t, t))
                if not t:
                    continue
                # o reconhecedor costuma comecar a palavra cedo demais; o fim dela e mais confiavel
                meio, m = (a + b) / 2, max((a + b) / 2, b - .05)
                if any(c0 <= meio and m < c1 for c0, c1 in self.p.get("cortes", [])):
                    continue
                if not any("fala" in q and (q["fala"][0] <= m < q["fala"][1] or q["fala"][0] <= meio < q["fala"][1]) for q in self.p["blocos"]):
                    continue
                # se o meio da palavra caiu numa pausa removida, ela entra no trecho seguinte
                s0, p, n = next((s for s in sorted(self.fala) if m < s[0] + s[2] / self.fps * self.vel), max(self.fala))
                k = lambda q: (p + min(max(self.q(q - s0), 0), n)) / self.fps
                out.append([t, k(a), max(k(b), k(a) + .05)])
        return out

    def grupos(self):
        """Divide cada frase em legendas de ate duas linhas, evitando terminar em palavra solta (de, que, sua...)."""
        L = self.e["legenda"]; out = []
        blocos = [x / self.fps for x in self.inicio_bloco]
        frases, at = [], []
        for w in self.palavras():
            if at and (at[-1][0][-1] in ".?!" or w[1] - at[-1][2] > .6 or any(at[-1][1] < b - .02 <= w[1] for b in blocos)):
                frases.append(at); at = []
            at.append(w)
        if at:
            frases.append(at)
        for f in frases:
            n = len(f); melhor = [0.0] + [1e9] * n; de = [0] * (n + 1)
            for j in range(1, n + 1):
                for i in range(j):
                    ws = [x[0] for x in f[i:j]]; d = f[j - 1][2] - f[i][1]
                    if self.quebra(ws) is None or (d > L["max_segundos"] and j - i > 1):
                        continue
                    c = 1 + max(0, .9 - d) * 3 + max(0, 16 - len(" ".join(ws))) * .08 + (0 if j == n else self.solta(ws[-1]))
                    c += .8 * any(w[-1] in ",;:" for w in ws[-3:-1])  # virgula quase no fim: melhor quebrar nela
                    if melhor[i] + c < melhor[j]:
                        melhor[j], de[j] = melhor[i] + c, i
            j, g = n, []
            while j:
                i = de[j]; g.append((f[i][1], f[j - 1][2], [x[0] for x in f[i:j]])); j = i
            out += g[::-1]
        # opcional: na tela dividida, legenda na emenda dos quadros (rosto muito perto da camera nao fica coberto)
        div, pos = [], 0
        for pl in self.planos:
            if pl["comp"] == "dividida" and L.get("y_dividida"):
                div.append((pos / self.fps, (pos + pl["n"]) / self.fps))
            pos += pl["n"]
        alt = lambda a: L["y_dividida"] if any(i - .05 <= a < f - .05 for i, f in div) else None
        out = [(*x, alt(x[0])) for x in out] + [(a, b, t.split(), y) for a, b, t, y in getattr(self, "extra", [])]
        out.sort(key=lambda x: x[0])
        # segura a legenda ate a proxima quando o intervalo e curto (evita piscar)
        r = []
        for i, (a, b, t, y) in enumerate(out):
            prox = out[i + 1][0] if i + 1 < len(out) else self.total / self.fps
            r.append((a, prox if prox - b < .35 else b + .15, t, y))
        return r

    SOLTAS = set("""a o as os e é ou de da do das dos em um uma no na nos nas que por para com sem se não nesse neste esse esses essa
        este muito muita muitas muitos mais sua seu suas seus meus minha dele vai você eu ele ser poder conseguir como quando enquanto
        ao à pra talvez quer já tem mas está até algo toda todo outra""".split())

    def solta(self, w):
        """Custo de terminar linha ou legenda nesta palavra."""
        return -.4 if w[-1] in ",;:.?!" else 1.0 if w.lower() in self.SOLTAS else 0

    def quebra(self, ws):
        """Indice da quebra de linha (0 = uma linha), ou None se nao cabe em duas."""
        cab = self.e["legenda"]["max_letras_linha"]
        if len(" ".join(ws)) <= cab:
            return 0
        op = []
        for i in range(1, len(ws)):
            x, y = len(" ".join(ws[:i])), len(" ".join(ws[i:]))
            if max(x, y) <= cab:
                op.append((abs(x - y) + 8 * self.solta(ws[i - 1]), i))
        return min(op)[1] if op else None

    def ass(self):
        L, T = self.e["legenda"], self.e["headline"]
        cor = lambda h: f"&H00{h[5:7]}{h[3:5]}{h[1:3]}"
        ts = lambda s: f"{int(s // 3600)}:{int(s // 60) % 60:02d}:{int(s) % 60:02d}.{min(99, int(round(s % 1 * 100))):02d}"
        linhas = [f"""[Script Info]
ScriptType: v4.00+
PlayResX: {self.W}
PlayResY: {self.H}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: L,{L['fonte']},{L['tamanho']},{cor(L['cor'])},{cor(L['cor'])},&H50000000,&H70000000,0,0,0,0,100,100,-0.5,0,1,2.5,2,2,{L['margem_lateral']},{L['margem_lateral']},{self.H - L['y_base']},1
Style: H,{T['fonte']},{T['tamanho']},{cor(T['cor'])},{cor(T['cor'])},&H40000000,&H60000000,0,0,0,0,100,100,-1,0,1,3.5,3,8,60,60,{T['y_topo']},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"""]
        srt = []
        limpa = lambda s: re.sub(r"[^\w ]", "", s.lower())
        alvo = [limpa(x).split() for x in self.p.get("destaques", [])]
        for i, (a, b, ws, y) in enumerate(self.grupos()):
            k = self.quebra(ws)
            if k is None:
                sys.exit(f"Legenda longa demais: {' '.join(ws)}")
            marca = set(); lw = [limpa(w) for w in ws]
            for f in alvo:
                for j in range(len(lw) - len(f) + 1):
                    if lw[j:j + len(f)] == f:
                        marca |= set(range(j, j + len(f)))
            tx = f"{{\\pos({self.W // 2},{y})}}" if y else ""
            for j, w in enumerate(ws):
                tx += ("" if j == 0 else "\\N" if k and j == k else " ")
                tx += f"{{\\c{cor(L['cor_destaque'])}&}}{w}{{\\c{cor(L['cor'])}&}}" if j in marca else w
            linhas.append(f"Dialogue: 0,{ts(a)},{ts(b)},L,,0,0,0,,{tx}")
            st = lambda s: f"{int(s // 3600):02d}:{int(s // 60) % 60:02d}:{int(s) % 60:02d},{min(999, int(s % 1 * 1000)):03d}"
            srt.append(f"{i + 1}\n{st(a)} --> {st(b)}\n{' '.join(ws)}\n")
        h = self.p.get("headline")
        if h:
            # a headline atravessa os cortes; em cada bloco vai para a altura que nao cobre o rosto
            fim = min(h.get("fim") or T["segundos"], self.total / self.fps)
            tx = re.sub(r"\*(.+?)\*", lambda m: f"{{\\c{cor(T['cor_destaque'])}&}}{m[1]}{{\\c{cor(T['cor'])}&}}",
                        h["texto"].replace("\n", "\\N"))
            ini = [q / self.fps for q in self.inicio_bloco] + [self.total / self.fps]
            for b, a, z in zip(self.p["blocos"], ini, ini[1:]):
                if a < fim:
                    y = T["y_topo"] if b["comp"] == "cena" else T["y_topo_" + b["comp"]]
                    linhas.append(f"Dialogue: 1,{ts(a)},{ts(min(z, fim))},H,,0,0,{y},,{tx}")
        (self.t / "legendas.ass").write_text("\n".join(linhas) + "\n", encoding="utf-8")
        s = self.d / "saida"; s.mkdir(exist_ok=True)
        (s / "legendas.srt").write_text("\n".join(srt), encoding="utf-8")
        return self.t / "legendas.ass"

    def monta(self):
        (self.t / "planos").mkdir(exist_ok=True)
        leg = self.ass()
        print(f"{len(self.planos)} planos, {self.total / self.fps:.1f}s")
        with ThreadPoolExecutor(4) as ex:
            som = ex.submit(self.audio)
            arqs = list(ex.map(self.plano, self.planos))
        w, norm = som.result()
        lista = self.t / "lista.txt"; lista.write_text("".join(f"file '{a.resolve()}'\n" for a in arqs))
        nome = "previa.mp4" if self.previa else self.p.get("arquivo", self.d.resolve().name + ".mp4")
        o = self.d / "saida" / nome
        esc = lambda p: str(Path(p).resolve()).replace("\\", "/").replace(":", "\\:")
        ff("-f", "concat", "-safe", 0, "-i", lista, "-i", w, "-vf", f"ass='{esc(leg)}':fontsdir='{esc(AQUI / 'fontes')}',format=yuv420p",
           "-af", norm, "-c:v", "libx264", "-preset", "ultrafast" if self.previa else "veryfast", "-crf", 26 if self.previa else 17,
           "-profile:v", "high", "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
           "-c:a", "aac", "-b:a", "192k", "-ar", SR, "-ac", 2, "-frames:v", self.total, "-movflags", "+faststart", o)
        mapa = [dict(bloco=i, comp=b["comp"], ini=round(p / self.fps, 2), nota=b.get("nota", "")) for i, (b, p) in enumerate(zip(self.p["blocos"], self.inicio_bloco))]
        grava(self.t / "mapa.json", dict(arquivo=str(o), total=self.total, fps=self.fps, blocos=mapa,
                                         cortes_visuais=[pl["pos"] / self.fps for pl in self.planos]))
        for m in mapa:
            print(f"{m['ini']:7.2f}s  {m['comp']:<9} {m['nota']}")
        print(o)


def revisar(a):
    d = Path(a.pasta); m = le(d / "trabalho/mapa.json"); o = m["arquivo"]; i = info(o)
    fps = m["fps"]; tempos = sorted({round(x / 2, 2) for x in range(0, 11)} | {round(c + .3, 2) for c in m["cortes_visuais"]})
    tempos = [t for t in tempos if t < i["dur"] - .05] + [round(i["dur"] - .1, 2)]
    sel = "+".join(f"eq(n,{round(t * fps)})" for t in tempos)
    for f in (d / "trabalho").glob("revisao_*.jpg"):
        f.unlink()
    ff("-i", o, "-vf", f"select='{sel}',scale=270:-2,drawtext=text='%{{pts\\:flt}}':fontsize=22:fontcolor=yellow:box=1:boxcolor=black:x=4:y=4,tile=7x3",
       "-fps_mode", "vfr", d / "trabalho/revisao_%02d.jpg")
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", o, "-vf", "scale=270:-2,blackdetect=d=0.1:pix_th=0.05,freezedetect=n=0.0005:d=0.7",
                        "-af", "ebur128=peak=true,silencedetect=n=-45dB:d=0.6", "-f", "null", "-"], capture_output=True, text=True).stderr
    lufs = re.findall(r"I:\s+(-?[\d.]+) LUFS", r)[-1]; pico = re.findall(r"Peak:\s+(-?[\d.]+) dBFS", r)[-1]
    print(f"{i['v']['width']}x{i['v']['height']} {i['v']['r_frame_rate']} {i['dur']:.2f}s {Path(o).stat().st_size / 1e6:.1f} MB | {lufs} LUFS, pico {pico} dBTP")
    print("quadros:", i["v"].get("nb_frames"), "esperado:", m["total"])
    for x in re.findall(r"(black_start.*|freeze_start.*|silence_start.*)", r):
        print("ATENCAO", x)
    for f in sorted((d / "trabalho").glob("revisao_*.jpg")):
        print(f)


ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
sp = ap.add_subparsers(dest="cmd", required=True)
x = sp.add_parser("preparar"); x.add_argument("pasta"); x.add_argument("--eu", required=True); x.add_argument("--cenas", required=True)
x = sp.add_parser("folha"); x.add_argument("pasta"); x.add_argument("ini", type=float); x.add_argument("fim", type=float)
x.add_argument("--fps", type=float, default=2); x.add_argument("--recorte"); x.add_argument("--fonte", default="cenas", choices=["cenas", "eu"])
x = sp.add_parser("montar"); x.add_argument("pasta"); x.add_argument("--previa", action="store_true")
x = sp.add_parser("revisar"); x.add_argument("pasta")
if __name__ == "__main__":
    a = ap.parse_args()
    if a.cmd == "montar":
        Montagem(a.pasta, a.previa).monta()
    else:
        dict(preparar=preparar, folha=folha, revisar=revisar)[a.cmd](a)
