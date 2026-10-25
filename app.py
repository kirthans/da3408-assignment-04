import io
import time
import zipfile

import pandas as pd
import streamlit as st
from streamlit.runtime.scriptrunner import get_script_run_ctx

import metrics as m
from captioner import Captioner, MODEL_NAME

IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".bmp", ".webp", ".gif")
MAX_ZIP_IMAGES = 200
MAX_FILE_BYTES = 25 * 1024 * 1024
MAX_UNZIPPED_BYTES = 400 * 1024 * 1024

st.set_page_config(page_title="Captioner", layout="wide")

st.markdown("""
<style>
.block-container {max-width: 1400px; padding-top: 2rem;}
h1 {font-weight: 600; letter-spacing: -0.02em; font-size: 1.6rem !important;}
.sub {color: #A1A1AA; margin-top: -0.6rem; max-width: 65ch;}
.caption-out {font-family: 'Geist Mono', monospace; font-size: 1.15rem; border-left: 3px solid #0072B2;
              padding: 0.6rem 1rem; background: #18181B; margin: 0.5rem 0 1rem;}
.bulk-out {border-left-color: #E69F00;}
.empty {border: 1px dashed #3F3F46; padding: 2rem; color: #A1A1AA; line-height: 1.7;}
.empty b {color: #F4F4F5; font-weight: 500;}
code {color: #56B4E9 !important; background: #18181B !important;}
.stat {font-family: 'Geist Mono', monospace; color: #A1A1AA; font-size: 0.85rem;}
</style>
""", unsafe_allow_html=True)


@st.cache_resource(show_spinner=False)
def load_model():
    m.start_metrics_server()
    return Captioner()


def client_info():
    ctx = get_script_run_ctx()
    session_id = ctx.session_id[:8] if ctx else "unknown"
    # streamlit gives None for localhost connections
    ip = st.context.headers.get("X-Forwarded-For", "").split(",")[0].strip()
    if not ip:
        ip = st.context.ip_address or "localhost"
    return ip.removeprefix("::ffff:"), session_id


def caption_one(model, data, mode):
    try:
        text = model.caption(data, mode)
        m.IMAGES_PROCESSED.labels(mode, "ok").inc()
        return text, None
    except Exception as e:
        m.IMAGES_PROCESSED.labels(mode, "failed").inc()
        m.ERRORS.labels(mode, type(e).__name__).inc()
        return None, f"{type(e).__name__}: {e}"


def single_mode(model, ip, sid):
    left, right = st.columns([5, 7], gap="large")
    with left:
        up = st.file_uploader("Image", type=[e[1:] for e in IMAGE_EXTS], key="single_up",
                              help="JPG, PNG, BMP, WEBP or GIF, up to 25 MB")
        go = st.button("Generate caption", type="primary", disabled=up is None)

    with right:
        if up is None:
            st.markdown('<div class="empty"><b>No image yet.</b><br>Pick a file on the left and press '
                        '<b>Generate caption</b>. The caption, the time it took and the image will show up here.</div>',
                        unsafe_allow_html=True)
            return
        data = up.getvalue()
        if go:
            m.REQUESTS.labels("single", ip, sid).inc()
            m.BYTES_RECEIVED.labels("single").inc(len(data))
            m.UPLOAD_SIZE.labels("single").observe(len(data))
            m.ACTIVE_REQUESTS.labels("single").inc()
            t0 = time.time()
            try:
                with st.status("Running BLIP on CPU...", expanded=False) as s:
                    text, err = caption_one(model, data, "single")
                    s.update(label="Failed" if err else "Done", state="error" if err else "complete")
            finally:
                m.ACTIVE_REQUESTS.labels("single").dec()
                m.REQUEST_TIME.labels("single").observe(time.time() - t0)
            st.session_state["single_result"] = (up.name, text, err, time.time() - t0)

        res = st.session_state.get("single_result")
        if res and res[0] == up.name:
            name, text, err, took = res
            if err:
                st.error(f"Could not caption {name}. {err}")
            else:
                st.markdown(f'<div class="caption-out">{text}</div>', unsafe_allow_html=True)
                st.markdown(f'<div class="stat">{name} · {took:.2f} s</div>', unsafe_allow_html=True)
        try:
            st.image(data, width=480)
        except Exception:
            st.warning("Preview not available for this file.")


def read_zip(data):
    files, skipped = [], []
    zf = zipfile.ZipFile(io.BytesIO(data))
    total = 0
    for info in zf.infolist():
        name = info.filename
        base = name.rsplit("/", 1)[-1]
        if info.is_dir() or name.startswith("__MACOSX") or base.startswith("."):
            continue
        if not base.lower().endswith(IMAGE_EXTS):
            skipped.append((name, "not_image"))
            continue
        if info.file_size > MAX_FILE_BYTES:
            skipped.append((name, "too_large"))
            continue
        if len(files) >= MAX_ZIP_IMAGES:
            skipped.append((name, "over_limit"))
            continue
        total += info.file_size
        if total > MAX_UNZIPPED_BYTES:
            skipped.append((name, "over_limit"))
            continue
        files.append((name, zf.read(info)))
    for _, reason in skipped:
        m.ZIP_SKIPPED.labels(reason).inc()
    return files, skipped


def bulk_mode(model, ip, sid):
    left, right = st.columns([5, 7], gap="large")
    with left:
        up = st.file_uploader("ZIP of images", type=["zip"], key="bulk_up",
                              help=f"Up to {MAX_ZIP_IMAGES} images, folders inside the ZIP are fine")
        go = st.button("Caption all", type="primary", disabled=up is None)

    with right:
        if up is None and "bulk_result" not in st.session_state:
            st.markdown('<div class="empty"><b>No ZIP yet.</b><br>Zip a folder of images and upload it on the left. '
                        'Each image gets a caption and you can download the results as CSV. '
                        'Non-image files are skipped, not counted as errors.</div>', unsafe_allow_html=True)
            return

        if go and up is not None:
            data = up.getvalue()
            m.REQUESTS.labels("bulk", ip, sid).inc()
            m.BYTES_RECEIVED.labels("bulk").inc(len(data))
            m.UPLOAD_SIZE.labels("bulk").observe(len(data))
            m.ACTIVE_REQUESTS.labels("bulk").inc()
            t0 = time.time()
            rows, status = [], "ok"
            try:
                try:
                    files, skipped = read_zip(data)
                except zipfile.BadZipFile:
                    m.ERRORS.labels("bulk", "BadZipFile").inc()
                    st.error("That file is not a valid ZIP archive.")
                    status = "bad_zip"
                    files, skipped = [], []

                if status == "ok" and not files:
                    st.warning("No images found inside the ZIP.")
                    status = "empty"

                if files:
                    m.LAST_BATCH_SIZE.set(len(files))
                    m.BULK_REMAINING.inc(len(files))
                    bar = st.progress(0.0, text=f"0 / {len(files)}")
                    for i, (name, img_bytes) in enumerate(files, 1):
                        t_img = time.time()
                        text, err = caption_one(model, img_bytes, "bulk")
                        m.BULK_REMAINING.dec()
                        rows.append({"file": name, "caption": text or "", "error": err or "",
                                     "seconds": round(time.time() - t_img, 2)})
                        bar.progress(i / len(files), text=f"{i} / {len(files)}  ·  {name}")
                    bar.empty()
                    if any(r["error"] for r in rows):
                        status = "partial"
            finally:
                m.ACTIVE_REQUESTS.labels("bulk").dec()
                took = time.time() - t0
                m.REQUEST_TIME.labels("bulk").observe(took)
                m.BULK_JOB_TIME.observe(took)
                m.BULK_JOBS.labels(status).inc()
            st.session_state["bulk_result"] = (rows, skipped, took)

        res = st.session_state.get("bulk_result")
        if not res:
            return
        rows, skipped, took = res
        if rows:
            ok = sum(1 for r in rows if not r["error"])
            st.markdown(f'<div class="stat">{ok}/{len(rows)} captioned · {len(skipped)} skipped · '
                        f'{took:.1f} s total · {took / len(rows):.2f} s per image</div>', unsafe_allow_html=True)
            df = pd.DataFrame(rows)
            st.dataframe(df, width="stretch", hide_index=True)
            st.download_button("Download CSV", df.to_csv(index=False), "captions.csv", "text/csv")
        if skipped:
            with st.expander(f"Skipped files ({len(skipped)})"):
                st.dataframe(pd.DataFrame(skipped, columns=["file", "reason"]), hide_index=True)


st.title("Captioner")
st.markdown(f'<p class="sub">Image captioning on CPU with <code>{MODEL_NAME}</code>. '
            f'Metrics on <code>:{m.METRICS_PORT}/metrics</code>.</p>', unsafe_allow_html=True)

# keep this slot in the same place every run, otherwise the tabs below remount and jump back to tab 1
slot = st.empty()
if "model_ready" not in st.session_state:
    with slot.status("Loading model (first run downloads ~1 GB)..."):
        model = load_model()
    slot.empty()
    st.session_state["model_ready"] = True
else:
    model = load_model()

ip, sid = client_info()
m.touch_session(sid)

tab1, tab2 = st.tabs(["Single image", "Bulk (ZIP)"])
with tab1:
    single_mode(model, ip, sid)
with tab2:
    bulk_mode(model, ip, sid)
