import io
import os
import time
import threading

import torch
from PIL import Image
from transformers import BlipForConditionalGeneration, BlipProcessor

import metrics as m

MODEL_NAME = "Salesforce/blip-image-captioning-base"
MAX_SIDE = 768

# leave a couple of cores free so the UI and prometheus stay responsive
torch.set_num_threads(max(1, (os.cpu_count() or 2) - 2))


class Captioner:
    def __init__(self):
        start = time.time()
        self.processor = BlipProcessor.from_pretrained(MODEL_NAME)
        self.model = BlipForConditionalGeneration.from_pretrained(MODEL_NAME)
        self.model.eval()
        self.lock = threading.Lock()

        param_bytes = sum(p.numel() * p.element_size() for p in self.model.parameters())
        m.MODEL_PARAM_BYTES.set(param_bytes)
        m.MODEL_LOAD_SECONDS.set(time.time() - start)
        m.MODEL_LOADED.set(1)
        m.MODEL_INFO.info({
            "model_name": MODEL_NAME,
            "device": "cpu",
            "torch_version": torch.__version__,
            "threads": str(torch.get_num_threads()),
        })

    def caption(self, image_bytes, mode):
        t0 = time.time()
        img = Image.open(io.BytesIO(image_bytes))
        img.load()
        m.IMAGE_MEGAPIXELS.labels(mode).observe(img.width * img.height / 1e6)
        img = img.convert("RGB")
        img.thumbnail((MAX_SIDE, MAX_SIDE))
        inputs = self.processor(images=img, return_tensors="pt")
        m.PREPROCESS_TIME.labels(mode).observe(time.time() - t0)

        m.QUEUE_WAITING.inc()
        t_wait = time.time()
        with self.lock:
            m.QUEUE_WAITING.dec()
            m.LOCK_WAIT.labels(mode).observe(time.time() - t_wait)
            t1 = time.time()
            with torch.inference_mode():
                out = self.model.generate(**inputs, max_new_tokens=30)
            m.INFERENCE_TIME.labels(mode).observe(time.time() - t1)

        text = self.processor.decode(out[0], skip_special_tokens=True).strip()
        m.TOKENS_GENERATED.labels(mode).inc(out.shape[1])
        m.CAPTION_WORDS.labels(mode).observe(len(text.split()))
        m.LAST_SUCCESS.set(time.time())
        return text
