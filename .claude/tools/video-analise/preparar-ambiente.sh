#!/usr/bin/env bash
# Instala (uma vez) o ambiente Python da skill /video-analise.
set -e
cd "$(dirname "$0")"
command -v ffmpeg >/dev/null || { echo "FFmpeg nao encontrado. Instale antes de continuar."; exit 1; }
[ -d venv ] || python3 -m venv venv
PY=venv/bin/python; [ -x "$PY" ] || PY=venv/Scripts/python.exe
"$PY" -c "import faster_whisper, cv2, numpy" 2>/dev/null || "$PY" -m pip -q install faster-whisper opencv-python-headless numpy
mkdir -p modelos
[ -f modelos/yunet.onnx ] || curl -fsSL -o modelos/yunet.onnx https://huggingface.co/opencv/face_detection_yunet/resolve/main/face_detection_yunet_2023mar.onnx
echo "Ambiente pronto: $(pwd)/$PY"
