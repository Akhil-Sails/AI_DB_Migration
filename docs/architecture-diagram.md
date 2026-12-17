# AgenticDBMigrator — Architecture Diagrams

These diagrams reflect the **target** architecture per the updated `architecture.md` (2026-06-10): Neo4j 5 Community + GDS (Louvain) as the persistent schema knowledge graph, replacing `networkx` and the `schema_cache` table.

> ⚠️ **Refactor pending:** The actual code for Epics 1-4 still uses `networkx` connected-components and `schema_cache` (see "Refactor Tasks (Neo4j Migration)" sections in `docs/epics/completed/epic-1-monorepo-foundation.md`, `epic-3-schema-analysis.md`, and `epic-4-clarify-stage.md`). These diagrams describe the design those refactors are working toward.

## 1. System Component Diagram

```mermaid
graph TB
    subgraph Browser["Browser (Local Network)"]
        DevUI["Developer UI<br/>localhost:4200"]
        TLUI["Tech Lead UI<br/>/review?token=UUID"]
    end

    subgraph Frontend["Angular 22 Frontend (Signals, Standalone)"]
        Dashboard["Dashboard<br/>(pipeline stages, ER diagram,<br/>table grid, agent questions, errors)"]
        Review["Review<br/>(mapping cards, git-diff,<br/>field editor, NL feedback)"]
        ActionItems["Action Items<br/>(role-filtered)"]
        Settings["Settings<br/>(connections, LLM config)"]
        ErDiagramFE["ER Diagram (D3)"]
        SocketSvc["SocketService<br/>(socket.io-client)"]
        PipelineSvc["PipelineService"]
        ErrorSvc["ErrorService"]
    end

    subgraph Backend["FastAPI + LangGraph Backend (Python 3.13)"]
        API["REST Routers<br/>connections, schema, clarify,<br/>mappings, migration, validation,<br/>action_items"]
        WS["Socket.IO Server<br/>(websocket/events.py)"]

        subgraph LangGraphPipeline["LangGraph Pipeline (StateGraph + SqliteSaver)"]
            Connect["connect_node"]
            Analyze["analyze_node<br/>(schema extract +<br/>write schema graph to Neo4j)"]
            Clarify["clarify_node<br/>(dual interrupt:<br/>Developer + Tech Lead;<br/>confirmed edges -> Neo4j)"]
            Propose["propose_node<br/>(GDS Louvain clustering +<br/>per-cluster LLM calls)"]
            ReviewNode["review_node<br/>(await Tech Lead approval)"]
            Approve["approve_node<br/>(hard gate)"]
            Migrate["migrate_node<br/>(batch + checkpoint)"]
            Validate["validate_node<br/>(parity + spot-check)"]
            Complete["complete_node"]

            Connect --> Analyze --> Clarify --> Propose --> ReviewNode --> Approve --> Migrate --> Validate --> Complete
        end

        subgraph Services["Services Layer"]
            SchemaExtractor["schema_extractor.py<br/>(LLM isolation boundary)"]
            MigrationEngine["migration_engine.py"]
            Validator["validator.py"]
            ErDiagramSvc["er_diagram.py"]
            SessionMgr["session_manager.py"]
            ReportGen["report_generator.py"]
            LLMCore["core/llm.py<br/>(provider abstraction)"]
        end

        subgraph Repositories["Repositories Layer (sole DB access)"]
            ActionItemsRepo["action_items.py"]
            MappingVersionsRepo["mapping_versions.py"]
            CheckpointRepo["migration_checkpoint.py"]
            SchemaGraphRepo["schema_graph.py<br/>(sole file that runs Cypher)"]
        end
    end

    subgraph Storage["Local Storage (.agenticdbmigrator/)"]
        LangGraphDB[("langgraph.db<br/>(SqliteSaver)")]
        AppDB[("app.db<br/>(action_items, mapping_versions,<br/>migration_checkpoints)")]
        EnvFile[(".env<br/>(credentials)")]
    end

    subgraph External["External Systems"]
        SQLServer[("SQL Server<br/>(source DB)")]
        Elasticsearch[("Elasticsearch 8.x<br/>(target)")]
        Groq["Groq Cloud LLM<br/>(default, swappable)"]
        Neo4jDB[("Neo4j 5 Community + GDS<br/>(schema knowledge graph:<br/>Table/Column/REFERENCES,<br/>Louvain community_id)")]
    end

    DevUI --> Dashboard
    DevUI --> Settings
    DevUI --> ActionItems
    TLUI --> Review
    TLUI --> ActionItems

    Dashboard --> ErDiagramFE
    Dashboard --> PipelineSvc
    Review --> PipelineSvc
    ActionItems --> PipelineSvc
    Settings --> PipelineSvc

    PipelineSvc --> SocketSvc
    PipelineSvc -->|REST| API
    SocketSvc <-->|Socket.IO events| WS
    PipelineSvc --> ErrorSvc

    API --> LangGraphPipeline
    API --> Repositories
    WS --> Repositories

    LangGraphPipeline --> Services
    LangGraphPipeline -->|checkpoint state| LangGraphDB
    Services --> Repositories
    Repositories --> AppDB

    LLMCore --> Groq
    SchemaExtractor --> SQLServer
    MigrationEngine --> SQLServer
    MigrationEngine --> Elasticsearch
    Validator --> Elasticsearch
    SchemaGraphRepo --> Neo4jDB
    Connect -.reads.-> EnvFile
```

## 2. End-to-End Pipeline Data Flow

```mermaid
flowchart LR
    A["SQL Server Schema"] --> B["schema_extractor.py<br/>sanitized PipelineMetadata"]
    B --> C["analyze_node<br/>write_schema_graph()<br/>-> Neo4j (Table/Column/REFERENCES)"]
    C --> D["clarify_node<br/>Developer confirms +<br/>Tech Lead approves w/ notes<br/>-> add_confirmed_relationship() -> Neo4j"]
    D --> E["propose_node (first call)<br/>run_community_detection()<br/>(GDS Louvain) -> community_id"]
    E --> F["propose_node<br/>get_clusters() -> 1 focused<br/>LLM call per cluster"]
    F --> G["mapping_versions (app.db)"]
    G --> H["Tech Lead Review<br/>(git-diff, field editor,<br/>NL feedback, approve/reject)"]
    H -->|approved_mappings| I["migrate_node<br/>SQL JOIN per batch"]
    I --> J["Elasticsearch _bulk writes<br/>(idempotent doc IDs)"]
    I --> K["migration_checkpoint (app.db)<br/>per-table/per-batch cursor"]
    J --> L["validate_node<br/>parity + spot-check"]
    L --> M["report_generator.py<br/>JSON / PDF report"]

    style B fill:#fff3cd,stroke:#856404
    style E fill:#d1ecf1,stroke:#0c5460
    style H fill:#d1ecf1,stroke:#0c5460
```

## 3. Real-Time Coordination (Action Items + Socket.IO)

```mermaid
sequenceDiagram
    participant Dev as Developer (browser)
    participant FE as Angular Frontend
    participant BE as FastAPI + Socket.IO
    participant LG as LangGraph Pipeline
    participant TL as Tech Lead (browser, ?token=UUID)

    LG->>BE: Pipeline event (e.g. CLARIFY question raised)
    BE->>BE: Write Action Item (app.db)
    BE-->>FE: socket: action_items:created
    BE-->>TL: socket: action_items:created (room review:{token})
    Dev->>FE: Answers question
    FE->>BE: POST /api/clarify/questions/{id}/developer-answer
    BE->>LG: resume interrupt()
    BE-->>FE: socket: action_items:status_changed
    LG->>BE: PROPOSE complete -> mapping_versions
    BE-->>TL: socket: mapping:version_created
    TL->>FE: Approves mapping
    FE->>BE: POST /api/mappings/{id}/approve
    BE->>LG: resume interrupt() (REVIEW node)
    BE-->>Dev: socket: pipeline:stage_changed (MIGRATE)
```
