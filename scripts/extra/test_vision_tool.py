# -*- coding: utf-8 -*-
import os, sys, json, asyncio, time, inspect
os.environ.setdefault("HOME", "/data/data/com.termux/files/home")
os.environ.setdefault("HERMES_HOME", "/data/data/com.termux/files/home/.hermes")
sys.path.insert(0, "/data/data/com.termux/files/usr/lib/hermes-agent/app")
import tools.schemas  # discovery
from tools.registry import registry

args = {
    "image_url": "/data/data/com.termux/files/home/.hermes/images/vision-test.png",
    "question": "Коротко: какие фигуры и цвета, какой текст написан? Ответь по-русски.",
}
t0 = time.time()
try:
    r = registry.dispatch("vision_analyze", args, task_id="visiontest")
    if inspect.isawaitable(r):
        r = asyncio.run(r)
    print("elapsed %.1fs" % (time.time() - t0))
    print("RESULT:", str(r)[:1800])
except Exception:
    import traceback
    traceback.print_exc()
