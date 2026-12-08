# LangGraph

```mermaid
graph TD
    START([START]) --> route
    route -->|knowledge| retrieve
    route -->|greeting, out of scope, or injection| refuse
    retrieve --> grade
    grade -->|relevant| answer
    grade -->|not relevant, first try| rewrite
    rewrite --> retrieve
    grade -->|not relevant after one rewrite| refuse
    answer -->|citation points at a retrieved chunk| END1([END])
    answer -->|no valid citation| refuse
    refuse --> END2([END: I don't know])
```

The team is fixed by the API key before `route` runs. Retrieval applies `team IN {caller team, all}` inside the vector query, then reranks. The answer node drops any citation that does not point at a retrieved chunk.
