#!/system/bin/sh
# NPU llama-server launcher: reads /data/local/tmp/npu-active.conf
# MODEL may point directly into ~/.hermes/models (under root) or to a copy in /data/local/tmp (fallback).
D=/data/local/tmp/llama-b13721
CONF=/data/local/tmp/npu-active.conf
[ -f "$CONF" ] || { echo "no $CONF"; exit 1; }
cd "$D" || exit 1
export LD_LIBRARY_PATH="$D/lib"
export ADSP_LIBRARY_PATH="$D/lib"
export GGML_HEXAGON_HOSTBUF=0
# burst: максимальные частоты HTP, DCVS выключен (замер 26.12.2026 на b13721: burst ~= best;
# high_performance/sustained_high_performance медленнее ~7%, balanced ~17%).
# Внимание: значение `performance` в этом билде неизвестно и падает обратно в burst.
# Для экономии батареи/меньшего нагрева верните balanced или power_saver.
export GGML_HEXAGON_POWER_MODE=burst
export GGML_HEXAGON_DEVICES="HTP0:0,HTP0:1,HTP0:2,HTP0:3"

MODEL=""; CTX=65536; ALIAS="npu-model"; EXTRA_ARGS=""
. "$CONF"
[ -n "$MODEL" ] || { echo "MODEL empty in $CONF"; exit 1; }
[ -f "$MODEL" ] || { echo "model file missing: $MODEL"; exit 1; }

pkill -f 'bin/llama-server' 2>/dev/null
sleep 1
nohup ./bin/llama-server -m "$MODEL" \
  -dev HTP0:0,HTP0:1,HTP0:2,HTP0:3 -ngl 99 \
  -c "$CTX" -t 6 --jinja --host 127.0.0.1 --port 8080 -np 1 \
  --load-mode none -ctk f16 -ctv q8_0 -fa on \
  $EXTRA_ARGS \
  > /data/local/tmp/hexserver.log 2>&1 &
echo "started pid $! model=$MODEL ctx=$CTX alias=$ALIAS extra=$EXTRA_ARGS"
