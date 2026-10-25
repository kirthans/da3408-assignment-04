import io
import os
import random
import urllib.request
import zipfile

OUT = "sample_data"
IMG_DIR = os.path.join(OUT, "images")
N_IMAGES = 40


def download_images():
    os.makedirs(IMG_DIR, exist_ok=True)
    for i in range(N_IMAGES):
        path = os.path.join(IMG_DIR, f"img_{i:02d}.jpg")
        if os.path.exists(path):
            continue
        w, h = random.choice([(640, 480), (1024, 768), (1600, 1200), (800, 800)])
        url = f"https://picsum.photos/seed/a4-{i}/{w}/{h}"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=30) as r, open(path, "wb") as f:
            f.write(r.read())
        print("got", path)


def make_zip(name, files, extra=None):
    with zipfile.ZipFile(os.path.join(OUT, name), "w") as z:
        for f in files:
            z.write(f, os.path.join("photos", os.path.basename(f)))
        for fname, data in (extra or {}).items():
            z.writestr(fname, data)
    print("made", name)


if __name__ == "__main__":
    download_images()
    imgs = sorted(os.path.join(IMG_DIR, f) for f in os.listdir(IMG_DIR))
    make_zip("small_8.zip", imgs[:8])
    make_zip("medium_20.zip", imgs[8:28])
    # some junk in here so the skipped / failed paths get exercised
    make_zip("messy_10.zip", imgs[28:36], {
        "notes.txt": b"not an image",
        "photos/broken.jpg": b"\xff\xd8\xff\xe0 this is not really a jpeg",
        "__MACOSX/._img.jpg": b"junk",
    })
    with open(os.path.join(OUT, "not_a_zip.zip"), "wb") as f:
        f.write(b"definitely not a zip file")
    print("done")
