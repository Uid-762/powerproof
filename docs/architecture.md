# Architecture

```text
datasheet URL / product page
        |
        v
  kb/resolver + downloader
        |
        v
  PDF pages -> FTS5 chunks -> citations
        |
        +--> curated/curated_facts.yaml -> PartProfile
        |
        v
  design/planner -- PowerSpec + profile + GB table pack
        |
        +--> DesignPlan (values, BOM, safety, layout constraints)
        |
        v
  PCB snapshot adapter (future EDA CLI output)
        |
        v
  safety/checker -> SafetyReport -> HTML/Markdown
```

The datasheet and standards layers are deliberately independent of the EDA
GUI.  The future `.eprj3` backend should produce a `PcbSnapshot` and apply
`DesignPlan.layout_constraints`; it should not duplicate safety rules.

