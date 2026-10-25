"""Drives the real Streamlit UI with headless browsers so the dashboard has traffic.

python load_test.py --users 3 --minutes 3
python load_test.py --url http://<lan-ip>:8501   (shows up as a different client_ip)
"""
import argparse
import glob
import os
import random
import threading
import time

from playwright.sync_api import sync_playwright


def wait_for_run(page, timeout):
    # streamlit shows the "Running..." widget while the script is executing
    status = page.locator('[data-testid="stStatusWidget"]')
    try:
        status.wait_for(state="attached", timeout=2000)
    except Exception:
        return
    status.wait_for(state="detached", timeout=timeout)


def run(page, tab, key, button, path, timeout):
    page.get_by_role("tab", name=tab).click()
    page.locator(f".st-key-{key} input[type=file]").set_input_files(path)
    # let the upload's own rerun finish first, a click during it can get lost
    page.locator(f".st-key-{key}").get_by_text(os.path.basename(path)).wait_for(timeout=30_000)
    wait_for_run(page, 30_000)
    btn = page.get_by_role("button", name=button)
    btn.wait_for(state="visible")
    page.wait_for_function("b => !b.disabled", arg=btn.element_handle(), timeout=30_000)
    btn.click()
    wait_for_run(page, timeout)


def single(page, images):
    run(page, "Single image", "single_up", "Generate caption", random.choice(images), 120_000)


def bulk(page, zips):
    run(page, "Bulk (ZIP)", "bulk_up", "Caption all", random.choice(zips), 600_000)


def user(uid, args, images, zips, stop_at):
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        while time.time() < stop_at:
            # fresh context every few actions = new session id
            ctx = browser.new_context()
            page = ctx.new_page()
            page.goto(args.url)
            page.wait_for_selector("text=Single image", timeout=300_000)
            for _ in range(random.randint(3, 6)):
                if time.time() > stop_at:
                    break
                try:
                    if random.random() < args.bulk_ratio:
                        print(f"[user {uid}] bulk")
                        bulk(page, zips)
                    else:
                        print(f"[user {uid}] single")
                        single(page, images)
                except Exception as e:
                    print(f"[user {uid}] failed: {e}")
                time.sleep(random.uniform(0.5, args.think))
            ctx.close()
        browser.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8501")
    ap.add_argument("--users", type=int, default=2)
    ap.add_argument("--minutes", type=float, default=3)
    ap.add_argument("--bulk-ratio", type=float, default=0.15)
    ap.add_argument("--think", type=float, default=4.0, help="max seconds between actions")
    args = ap.parse_args()

    images = glob.glob("sample_data/images/*.jpg")
    zips = glob.glob("sample_data/*.zip")
    if not images:
        raise SystemExit("run make_samples.py first")

    stop_at = time.time() + args.minutes * 60
    threads = [threading.Thread(target=user, args=(i, args, images, zips, stop_at)) for i in range(args.users)]
    for t in threads:
        t.start()
        time.sleep(2)
    for t in threads:
        t.join()
