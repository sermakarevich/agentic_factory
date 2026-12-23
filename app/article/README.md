# article app

A sketch or topic into an article: a structure job lays out sections by kind (explain, research, pointer), material for the research sections is found and judge-graded, web material is distilled into the knowledge base, then a links job indexes it and a writer job writes the article.

Workflow: `runners/temporal_agentic_factory/src/temporal_agentic_factory/workflows/article/` in the runner package; start it with `af run write_article ...` (see the root README).

```mermaid
flowchart TD
    req["sketch (+ optional topic)<br/>materials_per_section"] --> topics["list_topics activity"]
    topics --> struct["structure job (structurer)<br/>structured sections by kind"]
    struct --> gate{"structure_problems clean?"}
    gate -->|"no"| bad["fail: BadStructure"]
    gate -->|"yes"| loc["locate_article activity<br/>make article folder + sketch.md"]
    loc --> res["research jobs × non-pointer sections — parallel<br/>failure leaves section with no materials"]
    res --> judge["judge step × every material — parallel<br/>relevance + authority<br/>failure counts as relevance 0"]
    judge --> keep["keep: relevance ≥ min_relevance<br/>capped per section kind"]
    keep --> dedup{"material already in KB?"}
    dedup -->|"yes"| linkkb["linked in place"]
    dedup -->|"no, web"| dist["child distill × materials<br/>semaphore 3 · failure = skipped"]
    linkkb --> links
    dist --> links["links job (linker)<br/>index.md of materials"]
    links --> write["write job (writer)"]
    write --> out["return ArticleOutcome<br/>article, words, notes, spend"]
```

Degradation is deliberate: a failed research job or judge degrades that
material/section (empty or relevance 0) instead of failing the run; only
the structure, links and write jobs are fatal.
