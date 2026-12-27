-- Use the same diagnostic grouping and link grammar as the Tern integration.
local dir = arg[0]:match("^(.*)/") .. "/lib/"
if arg[1] == "link" then
  local link = dofile(dir .. "links.luau").parse(arg[2])
  if not link then
    os.exit(1)
  end
  for _, key in ipairs({ "action", "root", "path", "line", "col", "topic", "target", "tool", "overlay" }) do
    io.write(tostring(link[key] or ""), "\0")
  end
elseif arg[1] == "diagnostics" then
  local diagnostics = dofile(dir .. "diagnostics.luau")
  local lines = diagnostics.session(arg[2])
  for line in io.lines() do
    lines:add(line)
  end
  local groups = diagnostics.by_file(lines:result())
  for _, group in ipairs(groups) do
    print(group.path or "Project")
    for _, d in ipairs(group.items) do
      print(
        string.format("  %s:%s  %s  %s  %s", d.line or "-", d.col or "-", d.severity, d.code or d.tool or "", d.message)
      )
      local link = diagnostics.link(d)
      if link then
        print("    " .. link)
      end
    end
  end
end
