# DA3408 Assignment 4: Monitoring an Image Captioner

Streamlit app that captions images on CPU with `Salesforce/blip-image-captioning-base`, monitored with
Prometheus, node_exporter and Grafana.

## Where things are

| Item | Location |
|---|---|
| Python | `metrics.py` (all metric definitions), `captioner.py` and `app.py` (where they are recorded) |
| Node exporting | `prometheus/prometheus.yml` (scrape config), `docker-compose.yml` (node_exporter service) |
| Grafana dashboard | `grafana/dashboards/captioner.json` |
| Application logic | `app.py` (single image and bulk ZIP modes) |
| Alert rules | `prometheus/alerts.yml` |

Other files:

```
grafana/provisioning/  auto-loads the datasource and dashboard into grafana
make_samples.py        downloads 40 test images and builds test ZIPs into sample_data/
load_test.py           headless browsers that use the app, to generate traffic
.streamlit/            app theme
requirements.txt       python packages (torch is installed separately, see below)
```

## Setup

```bash
conda create -n da3408-a4 python=3.12 -y
conda activate da3408-a4
pip install --index-url https://download.pytorch.org/whl/cpu torch torchvision
pip install -r requirements.txt
playwright install chromium    # only for load_test.py
```

## Running

```bash
# Prometheus (9090), node_exporter (9100), Grafana (3000)
docker compose up -d

# App on 8501, metrics on 8000/metrics
streamlit run app.py
```

Open the app in a browser once. The model and the metrics server only start on the first page load.

Grafana is at http://localhost:3000 (admin / admin). The dashboard opens as the home page and refreshes every 5s.

```bash
# Traffic for the dashboard
python make_samples.py
python load_test.py --users 2 --minutes 3

# Same thing from the LAN IP, shows up as a second client_ip
python load_test.py --users 1 --minutes 3 --url http://<lan-ip>:8501

# Shut down
docker compose down
```

All three containers use host networking, so Prometheus can reach the app on `localhost:8000`.

## Metrics

| Type | Metric | Labels |
|---|---|---|
| Counter | `caption_images_processed_total` | mode, status |
| Counter | `caption_requests_total` | mode, client_ip, session_id |
| Counter | `caption_errors_total` | mode, error_type |
| Counter | `caption_upload_bytes_total` | mode |
| Counter | `caption_tokens_generated_total` | mode |
| Counter | `caption_bulk_jobs_total` | status |
| Counter | `caption_zip_skipped_files_total` | reason |
| Counter | `caption_sessions_started_total` | |
| Gauge | `caption_active_requests` | mode |
| Gauge | `caption_model_queue_waiting`, `caption_bulk_images_remaining`, `caption_last_batch_size` | |
| Gauge | `caption_model_loaded`, `caption_model_load_seconds`, `caption_model_parameter_bytes` | |
| Gauge | `caption_active_sessions`, `caption_last_success_timestamp_seconds` | |
| Histogram | `caption_inference_seconds`, `caption_preprocess_seconds`, `caption_lock_wait_seconds` | mode |
| Histogram | `caption_image_megapixels`, `caption_length_words` | mode |
| Histogram | `caption_bulk_job_seconds` | |
| Summary | `caption_request_seconds`, `caption_upload_size_bytes` | mode |
| Info | `caption_model_info` | model_name, device, torch_version, threads |

`mode` is `single` or `bulk`. `prometheus_client` also exports `process_*` metrics for the app process,
which the dashboard uses for the app's own CPU and memory.

## Dashboard rows

1. Health: app and node_exporter up/down, model loaded, firing alerts, uptime, error rate
2. Throughput: images/s, requests/min, in-flight requests, upload bandwidth
3. Latency: p50/p95 inference, time per stage, end to end request time, heatmap
4. Bulk jobs: images remaining, job outcomes, skipped files, image size and caption length
5. System resources: CPU vs images/s, CPU modes, memory, load, disk, network, disk space
6. Clients: requests per client IP and session

The shaded orange bands on the time series panels mark when a bulk ZIP job was running.

## Alerts

CaptionerDown, NodeExporterDown, HighInferenceLatency (p95 > 5s), HighErrorRate (> 10%),
HighCPU (> 90% for 1m), LowMemory (< 10% free), RequestsPilingUp (queue > 3).

Visible at http://localhost:9090/alerts and in the "Firing alerts" table on the dashboard.
Stopping the app fires CaptionerDown after about 15s.

## AI use

PromQL prompts for the alert rules are commented in `prometheus/alerts.yml`. The dashboard JSON can't
hold comments, so the prompts used for its queries are listed here:

- "PromQL for p50 and p95 of histogram caption_inference_seconds per mode over 30s"
- "PromQL mean of a prometheus summary from _sum and _count over 1m"
- "PromQL percent of CPU spent in each mode (user, system, iowait) averaged over all cores from node_cpu_seconds_total"
- "PromQL disk read/write bytes per second from node_exporter excluding loop devices"
- "PromQL network bytes per second excluding lo, docker and veth interfaces"
- "PromQL filesystem used fraction for ext4/xfs/btrfs from node_filesystem_avail_bytes and size"
- "Grafana prometheus annotation query that shades time ranges where a gauge is above 0"
