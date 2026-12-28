-- Native Rex dashboard for Elide's stderr event stream. No terminal scraping.
local bold = rex.tui.style({ bold = true })
local dim = rex.tui.style({ fg = "bright_black" })
local focus = rex.tui.style({ fg = "cyan", bold = true })
local warn = rex.tui.style({ fg = "yellow" })
local fail = rex.tui.style({ fg = "red" })
local plain = rex.tui.style({})
local prefix = "\030ELIDE_SERVE "
local function clean(s)
  return rex.text.truncate(tostring(s):gsub("%c", " "), 2048)
end
local function append(rows, item)
  table.insert(rows, item)
  if #rows > 200 then
    table.remove(rows, 1)
  end
end
local function latency(us)
  if us < 1000 then
    return string.format("%dµs", us)
  end
  if us < 1000000 then
    return string.format("%.2fms", us / 1000)
  end
  return string.format("%.2fs", us / 1000000)
end
local function receive(self, line, stderr)
  if stderr and line:sub(1, #prefix) == prefix then
    local ok, e = pcall(rex.json.decode, line:sub(#prefix + 1))
    if ok and type(e) == "table" then
      if e.type == "bound" and type(e.address) == "string" then
        self.address = clean(e.address)
        self.status = "Running"
        append(self.logs, "Listening on " .. self.address)
        return
      elseif
        e.type == "request"
        and type(e.path) == "string"
        and type(e.method) == "string"
        and type(e.status) == "number"
        and type(e.latency_us) == "number"
        and e.latency_us >= 0
      then
        self.count = self.count + 1
        self.tick = self.tick + 1
        if e.status >= 400 then
          self.errors = self.errors + 1
        end
        append(
          self.requests,
          { id = self.count, method = clean(e.method), path = clean(e.path), status = e.status, us = e.latency_us }
        )
        return
      end
    end
  end
  if line ~= "" then
    append(self.logs, clean(line))
  end
end
local function stream(self, stderr)
  local buffer = ""
  return function(data)
    buffer = buffer .. data
    local start = 1
    while true do
      local stop = buffer:find("\n", start, true)
      if not stop then
        break
      end
      receive(self, buffer:sub(start, stop - 1), stderr)
      start = stop + 1
    end
    buffer = buffer:sub(start)
    if #buffer > 65536 then
      buffer = "… oversized log line"
    end
    self.changed = true
  end
end
local function start(self)
  if self.proc or self.status == "Starting" then
    return
  end
  local port = tonumber(self.options.port)
  if not port or port % 1 ~= 0 or port < 0 or port > 65535 then
    self.status = "Invalid port"
    self:redraw()
    return
  end
  self.status = "Starting"
  self.address = "127.0.0.1:" .. port
  self.requests, self.logs, self.history = {}, {}, {}
  self.count, self.errors, self.tick, self.rate = 0, 0, 0, 0
  self.selected, self.logOffset = nil, 0

  self:redraw()
  -- Block callbacks are serialized. Wait in a plugin task so input and
  -- redraws keep running while the server streams events.
  rex.after(0.01, function()
    if self.closed then
      return
    end
    local env = { ELIDE_SERVE_EVENTS = "1" }
    if rex.exec.login_path then
      env.PATH = rex.exec.login_path()
    end
    local proc, why = rex.exec.start(
      { "elide", "serve", "--no-tui", "--host", "127.0.0.1", "--port", tostring(port), "." },
      { timeout = 86400, cwd = self.options.dir, env = env, stdout = stream(self, false), stderr = stream(self, true) }
    )
    if not proc then
      self.status = "Failed"
      append(self.logs, clean(why))
      self:redraw()
      return
    end
    self.proc = proc
    if self.closed then
      proc:kill()
      return
    end
    local result, err = proc:wait()
    if self.closed then
      return
    end
    self.rate = 0
    self.proc = nil
    if err and not self.stopping then
      append(self.logs, clean(err))
    end
    self.status = (self.stopping or (result and result.code == 0)) and "Stopped" or "Failed"
    self.stopping = false
    self:redraw()
    if self.restart then
      self.restart = false
      start(self)
    end
  end)
end
local levels = { " ", "▁", "▂", "▃", "▄", "▅", "▆", "▇", "█" }
local function spark(data, width, rows)
  local peak = 1
  local first = math.max(1, #data - width + 1)
  for i = first, #data do
    peak = math.max(peak, data[i])
  end
  local lines = {}
  for row = rows - 1, 0, -1 do
    local out = {}
    for i = first, #data do
      local level = math.ceil(rows * 8 * data[i] / peak) - 8 * row
      table.insert(out, levels[1 + math.max(0, math.min(8, level))])
    end
    table.insert(lines, table.concat(out))
  end
  return lines
end
local function draw(self, screen)
  local frame, footer = screen:cut_bottom(1)
  local w, h = frame.width, frame.height
  local function put(x, y, s, style, limit)
    local n = math.min(w - x + 1, limit or w)
    if n > 0 and y >= 1 and y <= h then
      frame:print(x, y, (style or plain)(rex.text.truncate(s, n)))
    end
  end
  local side = w >= 82 and h >= 14
  local right = side and w - 24 or w + 1
  local left = right - 4
  local t = self.requests
  local values, sorted = {}, {}
  for i, r in ipairs(t) do
    values[i] = r.us
    sorted[i] = r.us
  end
  table.sort(sorted)
  local function percentile(p)
    return #sorted == 0 and "—" or latency(sorted[math.ceil(#sorted * p)])
  end
  put(2, 1, "Serve", bold)
  put(10, 1, self.address, plain, w - 23)
  put(w - 11, 1, self.status, self.status == "Failed" and fail or bold)
  if self.owner == "agent" then
    put(2, 2, "MCP agent navigating  ·  Esc to take control", focus)
  elseif self.owner == "pending" then
    put(2, 2, "MCP navigation requested  ·  A allow  ·  Esc decline", warn)
  end
  local y = self.client and 4 or 3
  local function chart(top, title, data)
    local rows = math.min(4, math.max(1, math.floor((h - 12) / 2)))
    put(right, top, title, dim)
    for j, line in ipairs(spark(data, 23, rows)) do
      put(right, top + j, line, focus)
    end
    return top + rows + 2
  end
  if side then
    put(right, 3, "Metrics", bold)
    for i, pair in ipairs({
      { "RPS", self.rate },
      { "Errors", self.errors },
      { "p50", percentile(0.5) },
      { "p95", percentile(0.95) },
      { "p99", percentile(0.99) },
    }) do
      put(right, 3 + i, pair[1], dim)
      local val = tostring(pair[2])
      put(w - 1 - #val, 3 + i, val)
    end
    local nextRow = chart(10, "Requests / s", self.history)
    chart(nextRow, "Latency", values)
  else
    put(2, y, string.format("%d req/s    p95 %s    %d errors", self.rate, percentile(0.95), self.errors), dim, w - 2)
    y = y + 2
  end
  local logRows = h >= 15 and math.min(6, math.floor(h / 4)) or 0
  if self.logsFocused then
    logRows = math.max(1, h - y - 4)
  end
  local bottom = h - logRows - (logRows > 0 and 2 or 0)
  put(2, y, "Requests   " .. self.count, self.logsFocused and dim or bold, left)
  local latencyX = left - 9
  local statusX = latencyX - 8
  local showTime = left >= 41
  if not showTime then
    statusX = left - 4
  end
  put(4, y + 1, "Method", dim, 7)
  put(12, y + 1, "Path", dim, statusX - 13)
  put(statusX, y + 1, "HTTP", dim)
  if showTime then
    put(latencyX, y + 1, "Latency", dim)
  end
  local capacity = math.max(0, bottom - y - 1)
  if self.selected and self.selected <= self.count - #t then
    self.selected = nil
  end
  local selected = self.selected and self.selected - self.count + #t
  local first = math.max(1, math.min(#t - capacity + 1, (selected or #t) - math.floor(capacity / 2)))
  if #t == 0 then
    put(4, y + 2, "Waiting for requests…", dim, left - 4)
  end
  for i = first, math.min(#t, first + capacity - 1) do
    local r = t[i]
    local row = y + 2 + i - first
    if selected == i then
      put(2, row, "→", focus)
    end
    put(4, row, r.method, dim, 7)
    put(12, row, r.path, selected == i and bold or plain, statusX - 13)
    put(statusX, row, tostring(r.status), r.status >= 500 and fail or r.status >= 400 and warn or plain, 4)
    if showTime then
      put(latencyX, row, latency(r.us), plain, 10)
    end
  end
  if logRows > 0 then
    if selected and not self.logsFocused then
      local r = t[selected]
      put(2, bottom + 1, r.method .. " " .. r.path .. "  ·  " .. r.status .. "  ·  " .. latency(r.us), focus, left)
    end
    put(2, bottom + 2, "Logs", self.logsFocused and focus or bold)
    local endAt = #self.logs - self.logOffset
    for i = math.max(1, endAt - logRows + 1), endAt do
      put(4, bottom + 3 + i - math.max(1, endAt - logRows + 1), self.logs[i], dim, left - 3)
    end
  end
  footer:hints({
    { key = "tab", label = "focus" },
    { key = "j/k", label = "scroll" },
    { key = "esc", label = "live" },
    { key = "r", label = "restart" },
    { key = "s", label = "stop" },
  })
end
local function key(self, event)
  local k = event.key
  if k == "tab" then
    self.logsFocused = not self.logsFocused
  elseif k == "esc" or k == "escape" then
    self.selected = nil
    self.logOffset = 0
    self.logsFocused = false
  elseif k == "s" or k == "r" then
    if self.proc and not self.stopping then
      self.status = "Stopping"
      self.restart = k == "r"
      self.stopping = true
      self.proc:kill()
    elseif k == "r" then
      start(self)
    end
  elseif k == "j" or k == "down" or k == "k" or k == "up" then
    local delta = (k == "j" or k == "down") and 1 or -1
    if self.logsFocused then
      self.logOffset = math.max(0, math.min(#self.logs - 1, self.logOffset - delta))
    elseif #self.requests > 0 then
      self.selected =
        math.max(self.count - #self.requests + 1, math.min(self.count, (self.selected or self.count) - delta))
    end
  end
  self:redraw()
end
-- Navigation is leased to one client. No remote operation starts, stops or
-- restarts a server. Local interaction revokes the lease before acting.
local function ownership(self, state, client)
  self.owner = state
  self.client = client
  self.expires = client and rex.time.now() + 30 or nil
  self.revision = self.revision + 1
  self:emit("control", { owner = state, revision = tostring(self.revision) })
  self:redraw()
end
local function expire(self)
  if self.expires and rex.time.now() >= self.expires then
    ownership(self, "user")
  end
end
local function control(self, args)
  expire(self)
  local client, op = args.client, args.operation
  local ok = false
  if client == "" or #client > 80 then
    return { ok = false }
  end
  if op == "status" then
    ok = true
  elseif op == "request" and not self.client then
    ownership(self, "pending", client)
    ok = true
  elseif self.client == client then
    if op == "release" then
      ownership(self, "user")
      ok = true
    elseif self.owner == "agent" and (op == "next" or op == "previous" or op == "logs" or op == "live") then
      key(self, { key = ({ next = "j", previous = "k", logs = "tab", live = "escape" })[op] })
      self.expires = rex.time.now() + 30
      ok = true
    end
  end
  return {
    ok = ok,
    owner = self.owner,
    yours = self.client == client,
    revision = self.revision,
    status = self.status,
    requests = self.count,
    errors = self.errors,
    rps = self.rate,
    selected = self.selected,
    focus = self.logsFocused and "logs" or "requests",
  }
end
local function localKey(self, event)
  expire(self)
  if self.owner == "pending" and event.key == "a" then
    ownership(self, "agent", self.client)
    return
  end
  if self.client then
    ownership(self, "user")
  end
  key(self, event)
end
rex.block_type({
  methods = { navigation = { args = { client = "string", operation = "string" }, run = control } },
  events = { control = { owner = "string", revision = "string" } },
  name = "dev.elide.serve",
  title = "Elide Serve",
  options = { dir = "string", port = "string" },
  create = function(self)
    self.requests, self.logs, self.history = {}, {}, {}
    self.count, self.errors, self.tick, self.rate, self.logOffset = 0, 0, 0, 0, 0
    self.owner, self.revision = "user", 0
    self.address = ""
    start(self)
    self:every(0.1, function()
      if self.changed then
        self.changed = false
        self:redraw()
      end
    end)
    self:every(1, function()
      expire(self)
      if self.proc then
        self.rate = self.tick
        self.tick = 0
        append(self.history, self.rate)
        self:redraw()
      end
    end)
  end,
  close = function(self)
    self.closed = true
    if self.proc then
      self.proc:kill()
    end
  end,
  draw = draw,
  key = localKey,
})
