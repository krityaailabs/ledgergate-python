-- Section 11 (G5, lecture 11.4): the gateway's store for the list results and server/discover.
-- The server's caching hint is in the JSON body (ttlMs, cacheScope), not in an HTTP header, so the gateway
-- reads the body. It keeps a result only when the server marked it public and gave it a time-to-live above
-- zero; it never keeps a private result, an input-required result, or the reply to a retry. It answers from
-- the store only a caller whose token signature it checked (the user header is set), so a caller with no
-- token still gets LedgerGate's own 401. One store per gateway process: Envoy runs with --concurrency 1.

local store = {}            -- method -> { result = "<result JSON>", expires = <ms> }

-- The methods whose complete results carry a caching hint (MCP 2026-07-28, caching) and take no argument
-- but a cursor. resources/read also carries one; LedgerGate has no resources, so it is left out here.
local CANDIDATES = { ["server/discover"] = true, ["tools/list"] = true, ["prompts/list"] = true,
                     ["resources/list"] = true, ["resources/templates/list"] = true }

-- Where the value of a top-level member ("id", "result") or of a member of "result" starts and ends.
-- A small scanner instead of a JSON library: Envoy's Lua has none.
local function members(text)
  local top, inner = {}, {}
  local pending = {}                    -- depth -> { start, key } of a value not yet closed
  local depth, i, n = 0, 1, #text
  local in_result = false
  local function close(at)
    local p = pending[depth]
    if p == nil then return end
    local span = { p.start, at }
    if depth == 1 then top[p.key] = span else inner[p.key] = span end
    if depth == 1 and p.key == "result" then in_result = false end
    pending[depth] = nil
  end
  while i <= n do
    local c = text:sub(i, i)
    if c == '"' then
      local j = i + 1
      while j <= n do
        local d = text:sub(j, j)
        if d == "\\" then j = j + 2
        elseif d == '"' then break
        else j = j + 1 end
      end
      local k = j + 1
      while text:sub(k, k):match("%s") do k = k + 1 end
      if text:sub(k, k) == ":" and (depth == 1 or (depth == 2 and in_result)) then
        local key = text:sub(i + 1, j - 1)
        k = k + 1
        while text:sub(k, k):match("%s") do k = k + 1 end
        pending[depth] = { start = k, key = key }
        if depth == 1 and key == "result" then in_result = true end
        i = k
      else
        i = j + 1
      end
    else
      if c == "{" or c == "[" then depth = depth + 1
      elseif c == "}" or c == "]" then close(i - 1); depth = depth - 1
      elseif c == "," then close(i - 1) end
      i = i + 1
    end
  end
  return top, inner
end

local function value(text, span)
  if span == nil then return nil end
  return text:sub(span[1], span[2]):match("^%s*(.-)%s*$")
end

-- os.time() counts whole seconds: an entry may leave the store up to a second early, and the ttlMs a hit reports
-- may be up to a second high. Both are fine for a list that the server lets clients keep for minutes.
local function now_ms()
  return os.time() * 1000
end

function envoy_on_request(handle)
  local headers = handle:headers()
  local method = headers:get("mcp-method")
  if not CANDIDATES[method] then return end
  if headers:get("x-ledgergate-user") == nil then return end
  -- Answer from the store only a request LedgerGate would have answered: the current version, the headers
  -- the transport asks for, no Origin and no query string (LedgerGate checks both), and a body that agrees
  -- with the method header and says which version it speaks. Anything else goes on to a copy.
  if headers:get("mcp-protocol-version") ~= "2026-07-28" then return end
  if headers:get("origin") ~= nil or headers:get(":path") ~= "/mcp" then return end
  local accept = headers:get("accept") or ""
  if not (accept:find("application/json", 1, true) and accept:find("text/event-stream", 1, true)) then return end
  if not (headers:get("content-type") or ""):find("application/json", 1, true) then return end
  local body = handle:body()
  if body == nil then return end
  local text = body:getBytes(0, body:length())
  local top = members(text)
  if value(text, top["jsonrpc"]) ~= '"2.0"' or value(text, top["method"]) ~= '"' .. method .. '"' then return end
  local params = value(text, top["params"]) or ""
  if not params:find('"io.modelcontextprotocol/protocolVersion"%s*:%s*"2026%-07%-28"') then return end
  -- A later page, or a retry carrying the client's answers, is never served from the store.
  if params:find('"cursor"') or params:find('"requestState"') or params:find('"inputResponses"') then return end
  local key = method
  local entry = store[key]
  local id = value(text, top["id"])
  if entry and id and entry.expires > now_ms() then
    -- The stored result, under this request's own id, with the time-to-live that is left.
    local left = entry.expires - now_ms()
    local result = entry.before .. left .. entry.after     -- only the result's own ttlMs, not one in a description
    local reply = '{"jsonrpc":"2.0","id":' .. id .. ',"result":' .. result .. '}'
    handle:respond({ [":status"] = "200", ["content-type"] = "application/json",
                     ["x-gateway-cache"] = "hit" }, reply)
    return
  end
  handle:streamInfo():dynamicMetadata():set("gateway.cache", "key", key)
end

function envoy_on_response(handle)
  local meta = handle:streamInfo():dynamicMetadata():get("gateway.cache")
  if meta == nil then return end
  local headers = handle:headers()
  headers:add("x-gateway-cache", "miss")
  if headers:get(":status") ~= "200" then return end
  local ctype = headers:get("content-type") or ""
  if not ctype:find("application/json", 1, true) then return end
  local body = handle:body()
  if body == nil then return end
  local text = body:getBytes(0, body:length())
  local top, inner = members(text)
  local result = value(text, top["result"])
  if result == nil then return end
  if value(text, inner["resultType"]) == '"input_required"' then return end
  if value(text, inner["cacheScope"]) ~= '"public"' then return end
  local ttl = tonumber(value(text, inner["ttlMs"]) or "0") or 0
  if ttl <= 0 then return end
  -- Kept in two parts around the value of the result's own ttlMs member, so a hit can put the time left there.
  local span, at = top["result"], inner["ttlMs"]
  store[meta["key"]] = { before = text:sub(span[1], at[1] - 1), after = text:sub(at[2] + 1, span[2]),
                         expires = now_ms() + ttl }
end
