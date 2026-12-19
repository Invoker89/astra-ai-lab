#!/system/bin/sh
# VLM Qwen3-VL-2B на Hexagon NPU (порт 8084), модель читается из ~/.hermes/vision (нужен root)
D=/data/local/tmp/llama-b12977
V=/data/data/com.termux/files/home/.hermes/vision
cd "$D" || exit 1
export LD_LIBRARY_PATH="$D/lib"
export ADSP_LIBRARY_PATH="$D/lib"
export GGML_HEXAGON_HOSTBUF=0
export GGML_HEXAGON_POWER_MODE=balanced
export GGML_HEXAGON_DEVICES="HTP0:0,HTP0:1,HTP0:2,HTP0:3"
pkill -f 'port 8084' 2>/dev/null
sleep 1
nohup ./bin/llama-server \
  -m "$V/Qwen3-VL-2B-Instruct-Q4_K_M.gguf" \
  --mmproj "$V/mmproj-Qwen3-VL-2B-Instruct-Q8_0.gguf" \
  --no-mmproj-offload \
  -dev HTP0:0,HTP0:1,HTP0:2,HTP0:3 -ngl 99 \
  -c 8192 -t 6 --jinja --host 127.0.0.1 --port 8084 -np 1 \
  --load-mode none -ctk q8_0 -ctv q8_0 -fa on \
  > /data/local/tmp/vision-npu.log 2>&1 &
echo "started vlm-npu pid $!"
