# Publish the recorded campaigns as a web page

The two pages of this repository are static files: HTML, CSS, JavaScript and JSON. They make no model
call and need no API key. You can put them on any web server.

## Build the folder

Run `make setup` and `make evidence` once, then:

```bash
uv run --locked python -m lab site --output site
python3 -m http.server 8076 --bind 127.0.0.1 --directory site
```

Open <http://127.0.0.1:8076/> and stop the server with Ctrl-C. `index.html` shows the campaigns,
`memory.html` explains the memory tool. The command copies the recorded results into `site/artifacts/`.
It stops if the output folder exists, so choose a new name for each export.

To show your own campaigns, name their folder:

```bash
uv run --locked python -m lab site --campaign-release artifacts/my-agent-study --output my-site
```

## Put it on a server

Copy the whole folder. The links are relative, so a path such as `/labs/memory/` works. Then open both
pages and one evaluation report. The pages follow the light or dark setting of the browser. A theme
switch of the website around them has no effect.

## The recordings

[`reports/evidence.json`](../reports/evidence.json) holds the SHA-256 of the download, and each
recording has a manifest with the hash of every file. Git ignores `artifacts/`; the short reports and
three examples are in [`reports/`](../reports/).

If you change the instructions of the model, the stories or the evaluation, record a new campaign. A
change of the documentation does not need one.
