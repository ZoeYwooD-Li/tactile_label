# Annotation provenance

The source workbench did not store a per-row author field. To separate the records transparently, the split uses the last saved snapshot before the assistant RGB-labeling batches began (`annotations.json.before_A154.json`):

- **Human baseline (92 records):** 68 existing A-group left-attempt records, 20 existing A-group right-cluster records, and 4 legacy B-group records present in that snapshot. The user had described the existing labels as their own annotations.
- **AI-created (59 records):** records whose IDs were added after that baseline during the assistant RGB annotation batches. These records are not ground truth and should be reviewed before use as training labels.

The combined file adds `annotation_origin: human` or `annotation_origin: ai` so downstream code can keep the sets separate. This is a snapshot-based attribution; because the old data had no row-level author field, it cannot recover authorship for earlier edits that predate the snapshot. No source bag paths or raw sensor/camera recordings are included.
