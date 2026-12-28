local launcher = "elide-rex" -- replaced by the installer
-- Load from Rex init.lua with dofile. Put elide-rex on the shell PATH.
local function cwd()
  local ok, result = pcall(rex.block.call, "com.superlogical.terminal", "pwd", {})
  if ok and result and result.pwd then
    local path = result.pwd:match("^file://[^/]*(/.*)$")
    if path then
      return (path:gsub("%%(%x%x)", function(h)
        return string.char(tonumber(h, 16))
      end))
    end
  end
  local found, process = pcall(rex.block.call, "com.superlogical.terminal", "process", {})
  if found and process and process.foreground and process.foreground.cwd then
    return process.foreground.cwd
  end
  return rex.ui.input({ title = "Project directory" })
end

local actions = {
  { "build", "Build" },
  { "test", "Test" },
  { "coverage", "Browse coverage" },
  { "inspect", "Inspect source" },
  { "tests", "Project tests" },
  { "run", "Run" },
  { "debug", "Debug" },
  { "paused", "Watch paused source" },
  { "repl", "REPL" },
  { "notebook", "Notebook" },
  { "serve", "Serve directory", "." },
  { "install", "Install dependencies" },
  { "project", "Project info", "info" },
  { "toolchain", "Toolchains" },
  { "check", "Check" },
  { "fmt", "Check formatting", "--check" },
  { "help", "Help" },
  { "android", "Android devices", "list" },
  { "ios", "iOS devices", "list" },
  { "link", "Open Elide link" },
  { "source", "Open source" },
  { "compose", "Compose preview" },
  { "workspace", "Open workspace" },
  { "files", "Project files", "files" },
  { "results", "Test results", "tests" },
  { "timeline", "Build timeline", "build" },
  { "devices_android", "Choose Android target", "android" },
  { "devices_ios", "Choose iOS target", "ios" },
  { "trace", "Trace waterfall" },
  { "preview", "Compose gallery" },
}

local function launch(item)
  local dir = cwd()
  if not dir or dir == "" then
    return
  end
  if item[1] == "serve" and rex.plugin and rex.block_id then
    return rex.session.new_split({
      session_id = rex.session_id,
      anchor_id = rex.block_id,
      direction = "horizontal",
      side = "after",
      ratio = 0.55,
      focus = true,
      layout = rex.layout.block({ flavor = "dev.elide.serve", options = { dir = dir, port = "8080" } }),
    })
  end
  local command = { launcher, item[1], item[3] }
  if item[1] == "files" or item[1] == "results" or item[1] == "timeline" or item[1]:match("^devices_") then
    command[2] = "browse"
  end
  if
    item[1] == "trace"
    or item[1] == "preview"
    or item[1] == "inspect"
    or item[1] == "link"
    or item[1] == "compose"
    or item[1] == "source"
  then
    command[3] = rex.ui.input({ title = item[1] == "link" and "Elide link" or "File relative to the project root" })
    if not command[3] or command[3] == "" then
      return
    end
  end
  local function pane(cmd)
    return rex.layout.block({
      flavor = "com.superlogical.terminal.shell",
      options = { cwd = dir, command = cmd, exit = { on_completion = false } },
    })
  end
  local layout
  if item[1] == "workspace" then
    layout = rex.layout.horizontal(0.6, pane(nil), pane({ launcher, "project", "info" }))
  else
    layout = pane(command)
  end
  rex.session.new_window({ window_label = "Elide · " .. item[2], layout = layout })
end

local choices = {}
for i, item in ipairs(actions) do
  choices[i] = { id = tostring(i), title = item[2] }
  rex.action({
    name = "elide_" .. item[1],
    title = "Elide · " .. item[2],
    run = function()
      launch(item)
    end,
  })
end
rex.action({
  name = "elide",
  title = "Elide · Choose action…",
  run = function()
    local id = rex.ui.pick({ title = "Elide", items = choices })
    if id then
      launch(actions[tonumber(id)])
    end
  end,
})

if rex.plugin then
  rex.plugin({ name = "dev.elide", module = "elide_board" })
  rex.action({
    name = "elide_board",
    title = "Elide · Live workspace",
    run = function()
      local dir = cwd()
      if not dir or dir == "" then
        return
      end
      rex.session.new_window({
        window_label = "Elide",
        layout = rex.layout.block({ flavor = "dev.elide.workspace", options = { dir = dir } }),
      })
    end,
  })
end
