#!/system/bin/sh
# run-job.sh MODEL W H STEPS SEED OUTNAME PROMPT
D=/data/local/tmp/sd-hex
cd "$D" || exit 2
MODEL="$1"; W="$2"; H="$3"; STEPS="$4"; SEED="$5"; OUTFILE="$6"; PROMPT="$7"
case "$MODEL" in
  sd_turbo.safetensors|sdxl_turbo_fp16.safetensors) ;;
  *) echo "BAD_MODEL"; exit 3 ;;
esac
mkdir -p out
chmod 755 out 2>/dev/null
export LD_LIBRARY_PATH="$D/vk:$D/lib"
export ADSP_LIBRARY_PATH="$D/lib"
export GGML_HEXAGON_LIBHTP_DIR="$D/lib"
export GGML_HEXAGON_HOSTBUF=0
export GGML_HEXAGON_POWER_MODE=balanced
export GGML_HEXAGON_DEVICES="HTP0:0,HTP0:1,HTP0:2,HTP0:3"
export GGML_HEXAGON_RT_REPACK=0
export VK_ICD_FILENAMES="$D/vk/freedreno_icd.json"
export VK_DRIVER_FILES="$D/vk/freedreno_icd.json"
OUT="$D/out/$OUTFILE"
LOG="$D/out/$OUTFILE.log"
rm -f "$OUT" "$LOG"
T0=$(date +%s)
timeout 600 ./sd-cli-vkhex -m "$D/models/$MODEL" -p "$PROMPT" \
  --steps "$STEPS" --cfg-scale 1.0 -W "$W" -H "$H" -s "$SEED" --vae-tiling \
  --backend "te=vulkan0,vae=vulkan0,diffusion=HTP0:0" -o "$OUT" > "$LOG" 2>&1
RC=$?
T1=$(date +%s)
chmod 644 "$OUT" "$LOG" 2>/dev/null
echo "EXIT=$RC ELAPSED=$((T1-T0)) SIZE=$(stat -c%s "$OUT" 2>/dev/null || echo 0)"
exit $RC
