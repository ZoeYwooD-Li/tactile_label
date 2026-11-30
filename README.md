# Tactile Label

A local workstation for time-based tomato harvesting annotations. It reads ROS 2 SQLite bags without modifying them and displays three cameras, tactile deformation images, and force curves.

## Start

Requires Python 3.10+, Pillow, and ffmpeg. Install Python packages with `python3 -m pip install -r requirements.txt`.

To open one local bag:

```sh
./start.sh --bag /path/to/episode-directory
```

To open a list of bags, copy `cache/inventory.example.json` to `cache/inventory.json`, edit it to point to your bag files, then run:

```sh
./start.sh --inventory cache/inventory.json
```

The page opens at <http://127.0.0.1:8772/>. Only load bags you intend to inspect. The first read builds a local cache; later opens reuse it when source size and modification time are unchanged. Original bag files are read-only.

For a remote bag accessible over SSH, set `HARVEST_SSH_TARGET` to your own `user@host` before starting. No credentials or host-specific inventory are included in this repository.

## Annotation data

- `data/annotations.json` is the combined set loaded by the workstation.
- `data/annotations_human.json` contains the pre-existing human annotation baseline.
- `data/annotations_ai.json` contains records added in the assistant RGB labeling batches.
- `data/provenance.md` explains the split and its limits.

Bag paths in the committed annotations are normalized to identifiers such as `A/episode198`; no raw bags, recordings, cache, or machine-specific SFTP paths are included. The force unit is N (1 stored unit = 1 N). Right-hand ROS suffixes are mapped to physical finger names by `finger_mapping.py`.

When saved locally, new records are tagged as human. Editing an AI row preserves its AI origin and adds `human_reviewed`; the combined and split JSON files are updated together. Local history snapshots are stored in `data/history/` and are excluded from Git.

## What the workstation shows

- cam0 external view, cam1 right wrist, and cam2 left wrist, synchronized on the bag time base.
- Left and right fingertip deformation images, displayed by physical finger name.
- Signed Fx, Fy, Fz and force magnitude, in N. Gaps over 150 ms are not connected in force curves.
- Time-coded left-hand harvesting events and coarse right-hand tomato-cluster lift/hold labels.

See `docs/workbench-usage.md` for the full event definitions and timing behavior.
