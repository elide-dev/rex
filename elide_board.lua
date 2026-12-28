local launcher = "elide-rex" -- replaced by the installer
-- Rex 1.1 preview. The block owns navigation, the broker owns project state.
local actions = {
  { "Project tests", "tests" },
  { "Coverage", "coverage" },
  { "Debug", "debug" },
  { "Watch paused source", "paused" },
  { "Build", "build" },
  { "Run", "run" },
  { "Install dependencies", "install" },
  { "Check", "check" },
  { "Check formatting", "fmt", "--check" },
  { "Project details", "project", "info" },
  { "Toolchains", "toolchain" },
  { "REPL", "repl" },
  { "Notebook", "notebook" },
  { "Serve", "serve", "." },
  { "Android devices", "android", "list" },
  { "iOS devices", "ios", "list" },
  { "Help", "help" },
}
local selected = rex.tui.style({ reverse = true })
local heading = rex.tui.style({ bold = true, fg = "cyan" })
local muted = rex.tui.style({ fg = "bright_black" })
local panels = {
  { "f", "Files", "files" },
  { "t", "Test results", "tests" },
  { "c", "Measured files", "coverage" },
  { "b", "Build timeline", "build" },
  { "l", "Live tests", "live" },
  { "d", "Debugger", "debug" },
  { "a", "Android", "android" },
  { "i", "iOS", "ios" },
  { "x", "Trace", "trace" },
}
local home = {}
for _, action in ipairs(actions) do
  local command = { action[2], action[3] }
  table.insert(home, { title = action[1], open = command })
end
for _, panel in ipairs(panels) do
  table.insert(home, { title = panel[1] .. "   " .. panel[2], panel = panel })
end

local function fetch(self, command)
  local opts = { cwd = self.options.dir, timeout = 15 }
  if rex.exec.login_path then
    opts.env = { PATH = rex.exec.login_path() }
  end
  local result, why = rex.exec(command, opts)
  local ok, value = pcall(rex.json.decode, result and result.stdout or "")
  if ok and type(value) == "table" then
    return value
  end
  return nil, tostring(result and result.stderr or why or ""):match("[^\n]+") or "No project data"
end

local function refresh(self, background)
  self.revision = (self.revision or 0) + 1
  local revision = self.revision
  local panel = self.panel
  local command = { launcher, "summary" }
  if panel then
    command = { launcher, "panel", panel[3], tostring(self.page), self.query, self.filename }
    if not background then
      self.message = "Loading…"
      self.rows = {}
    end
    self:redraw()
  end
  local result, err = fetch(self, command)
  if revision ~= self.revision then
    return
  end
  self.message = err
  if panel then
    self.rows = result and result.rows or {}
    self.total = result and result.total or 0
    self.page = result and result.page or 0
    self.state.row = math.max(1, math.min(self.state.row, #self.rows))
  else
    self.summary = result
    self.rows = home
  end
  self:redraw()
end

local function enter(self, panel)
  self.panel = panel
  self.query = ""
  self.page = 0
  self.state.row = 1
  self.filename = nil
  if panel and panel[3] == "trace" then
    self.prompt = "Trace path"
    self.draft = ""
    self.rows = {}
    self.revision = (self.revision or 0) + 1
    self:redraw()
  else
    refresh(self)
  end
end

local function split(self, args)
  local command = { launcher }
  for _, arg in ipairs(args) do
    table.insert(command, arg)
  end
  local result, why = rex.session.new_split({
    session_id = rex.block(self.id).session_id,
    anchor_id = self.id,
    direction = "horizontal",
    side = "after",
    ratio = 0.65,
    focus = true,
    layout = args[1] == "serve" and rex.layout.block({
      flavor = "dev.elide.serve",
      options = { dir = self.summary and self.summary.root or self.options.dir, port = "8080" },
    }) or rex.layout.block({
      flavor = "com.superlogical.terminal.shell",
      options = {
        cwd = self.summary and self.summary.root or self.options.dir,
        command = command,
        exit = { on_completion = false },
      },
    }),
  })
  if not result then
    self.message = tostring(why)
  end
end

local function press(self, event)
  local key = event.key
  if self.prompt then
    if key == "escape" or key == "esc" then
      self.prompt = nil
      if self.panel[3] == "trace" and not self.filename then
        enter(self, nil)
      end
    elseif key == "enter" then
      if self.prompt == "Trace path" then
        self.filename = self.draft
      else
        self.query = self.draft
      end
      self.page = 0
      self.state.row = 1
      self.prompt = nil
      refresh(self)
    elseif key == "backspace" then
      self.draft = self.draft:gsub("[%z\1-\127\194-\244][\128-\191]*$", "")
    elseif key == "space" then
      self.draft = self.draft .. " "
    elseif #key == 1 or key:byte(1) >= 194 then
      self.draft = self.draft .. key
    end
    self:redraw()
    return
  end
  local row = self.rows[self.state.row]
  local action = ({ enter = "open", e = "edit", u = "run", p = "preview" })[key]
  if key == "j" or key == "down" then
    self.state.row = math.min(math.max(1, #self.rows), self.state.row + 1)
  elseif key == "k" or key == "up" then
    self.state.row = math.max(1, self.state.row - 1)
  elseif key == "g" then
    self.state.row = 1
  elseif key == "G" then
    self.state.row = math.max(1, #self.rows)
  elseif key == "r" then
    refresh(self)
  elseif key == "h" or key == "escape" or key == "esc" then
    enter(self, nil)
  elseif key == "/" and self.panel then
    self.prompt = "Filter"
    self.draft = self.query
  elseif self.panel and ((key == "]" and (self.page + 1) * 40 < self.total) or (key == "[" and self.page > 0)) then
    self.page = self.page + (key == "]" and 1 or -1)
    self.state.row = 1
    refresh(self)
  elseif key == "enter" and row and row.panel then
    enter(self, row.panel)
  elseif action and row and row[action] then
    split(self, row[action])
  else
    for _, p in ipairs(panels) do
      if key == p[1] then
        enter(self, p)
        break
      end
    end
  end
  self:redraw()
end

local function draw(self, screen)
  local frame, footer = screen:cut_bottom(1)
  local function line(y, text, style)
    if y > 0 and y <= frame.height then
      frame:print(1, y, style(rex.text.truncate(text, frame.width)))
    end
  end
  local summary = self.summary or {}
  local run = summary.runs and summary.runs[#summary.runs]
  local status = run and string.format("%s   %d passed   %d failed", run.status, run.passed, run.failed)
  local title = self.panel and self.panel[2] or "Workspace"
  line(1, "Elide  /  " .. title .. "  ·  " .. (summary.root or self.options.dir or ""), heading)
  local count = math.max(1, frame.height - 4)
  local top = math.max(1, self.state.row - count + 1)
  local info = self.panel
    and string.format(
      "%d %s   page %d   %s",
      self.total,
      self.total == 1 and "result" or "results",
      self.page + 1,
      self.query
    )
  line(2, self.message or info or status or "No recent project tests", muted)
  for i = top, math.min(#self.rows, top + count - 1) do
    local active = i == self.state.row
    line(3 + i - top, (active and " › " or "   ") .. self.rows[i].title, active and selected or muted)
  end
  local row = self.rows[self.state.row] or {}
  local hints = {}
  if row.edit then
    table.insert(hints, "e edit")
  end
  if row.run then
    table.insert(hints, "u run")
  end
  if row.preview then
    table.insert(hints, "p preview")
  end
  if self.panel then
    line(frame.height - 1, row.detail or "", heading)
    line(
      frame.height,
      self.prompt and (self.prompt .. " › " .. self.draft .. "_")
        or table.concat(hints, "  ") .. "   / filter   [ ] page   h home",
      muted
    )
  else
    line(frame.height - 1, "f Files   t Tests   c Coverage   b Build   d Debug", heading)
    line(frame.height, "l Live tests   a Android   i iOS   x Trace", muted)
  end
  footer:hints({ { key = "j/k", label = "move" }, { key = "enter", label = "open" }, { key = "r", label = "refresh" } })
end

rex.block_type({
  name = "dev.elide.workspace",
  title = "Elide workspace",
  options = { dir = "string" },
  create = function(self)
    self.rows = home
    self.page, self.total, self.query = 0, 0, ""
    self.state.row = math.max(1, math.min(#home, self.state.row or 1))
    self:after(0.1, function()
      if not self.panel then
        refresh(self)
      end
    end)
    self:every(5, function()
      if not self.prompt and (not self.panel or self.panel[3] == "live" or self.panel[3] == "debug") then
        refresh(self, true)
      end
    end)
  end,
  draw = draw,
  key = press,
})

-- Load the native dashboard and its navigation methods in the dev.elide plugin.
require("elide_serve")
