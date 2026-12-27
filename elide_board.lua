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

local function refresh(self)
  local opts = { cwd = self.options.dir, timeout = 4 }
  if rex.exec.login_path then
    opts.env = { PATH = rex.exec.login_path() }
  end
  local result, why = rex.exec({ launcher, "summary" }, opts)
  local ok, value = pcall(rex.json.decode, result and result.stdout or "")
  if ok and type(value) == "table" and value.root then
    self.summary = value
    self.message = nil
  else
    self.message = (result and result.stderr or why or "No project"):match("[^\n]+") or "No project"
  end
  self:redraw()
end

local function press(self, event)
  local key = event.key
  if key == "j" or key == "down" then
    self.state.row = math.min(#actions, self.state.row + 1)
  elseif key == "k" or key == "up" then
    self.state.row = math.max(1, self.state.row - 1)
  elseif key == "r" then
    refresh(self)
  elseif key == "enter" then
    local action = actions[self.state.row]
    local root = self.summary and self.summary.root or self.options.dir
    local result, why = rex.session.new_split({
      session_id = rex.block(self.id).session_id,
      anchor_id = self.id,
      direction = "horizontal",
      side = "after",
      ratio = 0.65,
      focus = true,
      layout = rex.layout.block({
        flavor = "com.superlogical.terminal.shell",
        options = {
          cwd = root,
          command = { launcher, action[2], action[3] },
          exit = { on_completion = false },
        },
      }),
    })
    if not result then
      self.message = tostring(why)
    end
  end
  self:redraw()
end

local function draw(self, screen)
  local frame, footer = screen:cut_bottom(1)
  local function line(y, text, style)
    if y <= frame.height then
      frame:print(1, y, style(rex.text.truncate(text, frame.width)))
    end
  end
  local summary = self.summary or {}
  line(1, "Elide  ·  " .. (summary.root or self.options.dir or "Workspace"), heading)
  local run = summary.runs and summary.runs[#summary.runs]
  local status = run and string.format("%s   %d passed   %d failed", run.status, run.passed, run.failed)
  line(2, self.message or status or "No recent project tests", muted)
  local detail = type(summary.debug) == "table" and ("Debugger  ·  " .. summary.debug.state)
  if run and run.failures[1] then
    detail = run.failures[1].name
  end
  if detail then
    line(3, detail, heading)
  end
  local count = math.max(1, frame.height - 3)
  local top = math.max(1, self.state.row - count + 1)
  for i = top, math.min(#actions, top + count - 1) do
    local text = actions[i][1]
    if i == self.state.row then
      line(4 + i - top, " › " .. text, selected)
    else
      line(4 + i - top, "   " .. text, muted)
    end
  end
  footer:hints({ { key = "j/k", label = "move" }, { key = "enter", label = "open" }, { key = "r", label = "refresh" } })
end

rex.block_type({
  name = "dev.elide.workspace",
  title = "Elide workspace",
  options = { dir = "string" },
  create = function(self)
    self.state.row = math.min(#actions, self.state.row or 1)
    self:after(0.1, function()
      refresh(self)
    end)
    self:every(5, function()
      refresh(self)
    end)
  end,
  draw = draw,
  key = press,
})
