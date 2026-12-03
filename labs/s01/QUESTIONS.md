# Lab s01 worksheet

Run the commands in the section handout. Write what you observe into `answers.json`
(replace each `null`; keep numbers as numbers and text in quotes). Then run the lab check.

| Key | What to write |
|---|---|
| `supported_version` | The protocol version listed by server/discover |
| `server_name` | The server name inside _meta of the discover result |
| `tools_list_ttl_ms` | ttlMs on the tools/list result |
| `tools_list_cache_scope` | cacheScope on the tools/list result |
| `mismatch_http_status` | HTTP status when Mcp-Method disagrees with the body |
| `mismatch_error_code` | JSON-RPC error code in that same response |
| `get_http_status` | HTTP status of a GET on the MCP endpoint |
| `lg003_closes` | Closing time of branch LG-003, from get_branch_hours |
| `first_booking_result_type` | resultType of the first book_branch_appointment call |
| `final_booking_status` | status after you retry with an accepted answer |
