# minimal_workspace

This is a small example input workspace for ClothBenchAgent.

It is intentionally lightweight. The purpose is to test the framework's **artifact construction pipeline**, not to claim any physical benchmark result.

From the repository root you can build it with:

```bash
python3 -m clothbenchagent build examples/minimal_workspace ./demo_artifact_pack
```

You can also inspect the editable workspace structure and use it as a template for a new project:

- `project.json`
- `source_labels.csv`
- `raw_data_inventory_private.csv`
- `cases/demo_drag_case/*`
