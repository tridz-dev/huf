# Knowledge and OCR queues

Knowledge ingestion, bulk imports, indexing, memory projection and File-upload OCR run on RQ queues chosen by the router in `huf/ai/runtime/queues.py`. Agent-run queues are not affected.

## Kinds

| Kind | Jobs | Default queue |
| --- | --- | --- |
| `knowledge` | bulk ingestion slices and scans, rebuild index, Knowledge Input processing and re-index, Problems retry, memory projection | `long` for bulk slices, scans, rebuild and retry; `default` for the rest |
| `ocr` | text extraction on File upload | `default` (timeout 300 s) |

With `huf_queue_map` unset, every job keeps its historical queue and timeout.

## Enable a dedicated worker

1. Declare the queue in `sites/common_site_config.json` (Frappe rejects unknown queues):

   ```json
   {"workers": {"huf-knowledge": {"timeout": 1800}, "huf-ocr": {"timeout": 600}}}
   ```

2. Map the kinds in the site config:

   ```json
   {"huf_queue_map": {"knowledge": {"queue": "huf-knowledge", "timeout": 1800}, "ocr": "huf-ocr"}}
   ```

   The mapped `timeout` is a floor: it raises a job's timeout, never lowers it. A mapped queue replaces the legacy queue for every job of that kind, and some knowledge jobs (rebuild index, Problems retry) pass no timeout, so set the `workers` timeout for the queue to at least 1800 s.

3. Start workers: `bench worker --queue huf-knowledge` (and `--queue huf-ocr`). See `docker/compose.queues.yml` for `worker-huf-knowledge` and `worker-huf-ocr`.

## Strict mode

`huf_queue_strict: 0` (default): if the mapped queue has no worker, the job is logged under "Huf Queue Router" and falls back to its legacy queue, never dropped. `huf_queue_strict: 1`: enqueueing throws instead. OCR on File upload never fails the upload: in strict mode the error is logged and extraction is skipped.

## Sizing

- Bulk slices are long-running, so one worker per concurrent import you want; start with 1 to 2 `huf-knowledge` workers.
- OCR is CPU heavy and runs on every File upload; size `huf-ocr` workers to CPU cores available for it (usually 1 per 1 to 2 cores).
- Each worker holds a DB connection and an embedding/OCR working set; watch memory before adding more.
- Check queue length and workers with the Huf queue doctor (`huf.ai.runtime.doctor`).
