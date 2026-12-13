# Database Schema

```mermaid
erDiagram
  documents ||--o{ document_pages : has
  documents ||--o{ invoices : yields
  documents ||--o{ processing_events : logs
  documents ||--o{ chunks : indexed_in
  invoices ||--o{ line_items : contains
  invoices ||--o{ validation_errors : flagged_with
  invoices ||--o{ corrections : audited_by

  documents {
    uuid id PK
    uuid batch_id
    text original_filename
    text file_type
    text file_hash
    text storage_path
    bigint size_bytes
    int page_count
    text status
    text error_message
    timestamptz uploaded_at
    timestamptz completed_at
    int processing_ms
  }

  invoices {
    uuid id PK
    uuid document_id FK
    int page_start
    int page_end
    text invoice_number
    date invoice_date
    text supplier_name
    text customer_name
    numeric subtotal
    numeric tax
    numeric total
    text currency
    jsonb field_confidence
    jsonb raw_llm_output
    text review_status
  }
```
