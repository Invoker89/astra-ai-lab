#!/data/data/com.termux/files/usr/bin/bash
set -e
export HOME=/data/data/com.termux/files/home
export PREFIX=/data/data/com.termux/files/usr
LIB="$PREFIX/lib"
STAGE="$HOME/vk-turnip-stage"
rm -rf "$STAGE"
mkdir -p "$STAGE"
declare -A seen
queue=("$LIB/libvulkan.so.1.4.371" "$LIB/libvulkan_freedreno.so")
while [ ${#queue[@]} -gt 0 ]; do
  f="${queue[0]}"
  queue=("${queue[@]:1}")
  [ -f "$f" ] || continue
  if [ -n "${seen[$f]}" ]; then continue; fi
  seen[$f]=1
  cp -L "$f" "$STAGE/$(basename "$f")"
  deps=$(ldd "$f" 2>/dev/null | awk '{for(i=1;i<=NF;i++) if($i ~ /^\/data\/data\/com\.termux/) print $i}' | sort -u)
  for d in $deps; do
    if [ -z "${seen[$d]}" ]; then queue+=("$d"); fi
  done
done
cp -L "$LIB/libvulkan.so.1.4.371" "$STAGE/libvulkan.so"
cp -L "$LIB/libvulkan.so.1.4.371" "$STAGE/libvulkan.so.1"
for f in "$STAGE"/libz.so.*; do [ -f "$f" ] && cp -L "$f" "$STAGE/libz.so.1"; done
for f in "$STAGE"/libzstd.so.*; do [ -f "$f" ] && cp -L "$f" "$STAGE/libzstd.so.1"; done
cat > "$STAGE/freedreno_icd.json" <<'EOF'
{
    "ICD": {
        "api_version": "1.4.363",
        "library_arch": "64",
        "library_path": "/data/local/tmp/sd-hex/vk/libvulkan_freedreno.so"
    },
    "file_format_version": "1.0.1"
}
EOF
ls -la "$STAGE" | head -40
tar czf "$HOME/vk-turnip.tar.gz" -C "$STAGE" .
ls -la "$HOME/vk-turnip.tar.gz"
