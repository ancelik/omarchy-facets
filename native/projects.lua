-- Loaded last from the user's bindings. Omarchy still owns monitor identities,
-- the digit bindings, window placement, the bar and the rest of the session.
local M = o.workspaces
local workspace_id = M.workspace_id
local reconcile = M.reconcile
local P = {}
o.projects = P

local prefix = os.getenv("HOME") .. "/.local/state/omarchy-projects/bin:"
local path = os.getenv("PATH") or "/usr/bin"
if path:sub(1, #prefix) ~= prefix then hl.env("PATH", prefix .. path) end

-- Inspect the completed configuration outside the compositor. Hyprland's
-- Lua API cannot enumerate bindings and synchronous self-IPC would block it.
local plugin = '$HOME/.config/omarchy/plugins/io.github.ancelik.facets'
local controller = '"' .. plugin .. '/native/navigate" '
local shortcuts = {
  next = {"SUPER + Page_Down", "Next facet"},
  previous = {"SUPER + Page_Up", "Previous facet"},
}
function P.bind_facet(action)
  local row = shortcuts[action]
  if not row then return end
  -- Keep the original command for a shell without the widget. A timed-out
  -- request might already be running, so never replay it blindly.
  local jump = '/usr/bin/omarchy-shell io.github.ancelik.facets jump ' .. action
  local fallback = 'case "$reply" in "fallback"|"Target not found."|"Function not found."|"omarchy-shell is not running"|"omarchy-shell is not ready") '
  o.bind(row[1], row[2], 'reply=$(' .. jump .. ' 2>&1); ' .. fallback .. controller .. action .. ';; esac')
  shortcuts[action] = nil
end
hl.timer(function() hl.exec_cmd('/usr/bin/python -EsB "' .. plugin .. '/projects.py" bindings') end, {type="oneshot", timeout=150})

local function valid(id)
  return id and (id:match("^[abc]$") or (#id == 16 and id:match("^[0-9a-f]+$")))
end

local function group(ws)
  local id, block, slot = (ws and ws.name or ""):match("^proj%-([a-f0-9]+)%-(%d+)%-(%d+)$")
  if valid(id) then return id, tonumber(slot), tonumber(block) end
  return "main", ws and ws.id
end

local function target(id, m, slot)
  local number = workspace_id(m, slot)
  if id == "main" then return number end
  return "name:proj-" .. id .. "-" .. ((number - 1) // 10) .. "-" .. slot
end

-- The original focus and move_window closures both resolve this on each press.
function M.workspace_id(m, slot)
  return target(group(m.active_workspace), m, slot)
end

local last, named_main = {}, {}
local desktop, positions = nil, {}
local function display(m, id, slot)
  local dest = target(id, m, slot)
  -- A user-defined Main workspace has no slot number. Restore it only if
  -- it still exists on this monitor. Never recreate it or move its windows.
  if id == "main" and named_main[m.name] then
    local previous = hl.get_workspace(named_main[m.name])
    if previous and previous.monitor and previous.monitor.name == m.name then
      dest = named_main[m.name]
    end
    named_main[m.name] = nil
  end
  local existing = hl.get_workspace(dest)
  if existing and existing.monitor and existing.monitor.name ~= m.name then
    hl.dispatch(hl.dsp.workspace.move({workspace=tostring(dest), monitor=m.name}))
  end
  if not m.focused then hl.dispatch(hl.dsp.focus({monitor=m.name})) end
  if m.active_special_workspace then
    local special = m.active_special_workspace.name:gsub("^special:", "")
    hl.dispatch(hl.dsp.workspace.toggle_special(special))
  end
  if group(m.active_workspace) ~= id or m.active_workspace.name ~= tostring(dest):gsub("^name:", "") then
    hl.dispatch(hl.dsp.focus({workspace=tostring(dest)}))
  end
end

function P.show(id, slots, focus)
  if id ~= "main" and not valid(id) then return end
  desktop, positions = id, slots
  for _,m in ipairs(hl.get_monitors()) do
    if not m.is_mirror and slots[m.name] then
      local prev = group(m.active_workspace)
      if prev == "main" then
        local w = m.active_workspace
        named_main[m.name] = w and not w.id and not w.special and ("name:" .. w.name) or nil
      else
        last[prev] = last[prev] or {}
        last[prev][m.name] = "name:" .. m.active_workspace.name
      end
    end
  end
  for _,m in ipairs(hl.get_monitors()) do
    if not m.is_mirror and slots[m.name] and m.name ~= focus then
      display(m, id, slots[m.name])
    end
  end
  local m = hl.get_monitor(focus)
  if m and slots[focus] then display(m, id, slots[focus]) end
end

-- Omarchy's reconciler assumes numeric IDs. A named workspace has none.
-- Preserve the visible project during theme reloads and monitor hotplug.
function M.reconcile(added, gone)
  local active, named = nil, false
  for _,w in ipairs(hl.get_workspaces()) do
    if not w.special and not w.id then
      named = true
      if group(w) ~= "main" and w.active and w.monitor and w.monitor.name ~= gone then active = group(w) end
    end
  end
  if not named then return reconcile(added, gone) end
  local m = added and hl.get_monitor(added)
  if m and active and not m.is_mirror then display(m, active, 1) end
end

-- Keep next, previous, wheel and former-workspace navigation in one desktop.
function P.cycle(delta)
  return function()
    local m = hl.get_active_monitor()
    local id = group(m.active_workspace)
    local candidates, named = {}, false
    for _,w in ipairs(hl.get_workspaces()) do
      local g, slot = group(w)
      if g ~= "main" then named = true end
      if g == id and not w.special and w.monitor and w.monitor.name == m.name then
        candidates[#candidates+1] = {slot=slot or 0, name=w.name}
      end
    end
    if not named then
      local orig = delta == 0 and "previous_per_monitor" or (delta > 0 and "m+1" or "m-1")
      return hl.dispatch(hl.dsp.focus({workspace=orig}))
    end
    if delta == 0 then
      local prior = hl.get_last_workspace(m.name)
      if prior and group(prior) == id and not prior.special then
        hl.dispatch(hl.dsp.focus({workspace="previous_per_monitor"}))
      end
      return
    end
    if #candidates < 2 then return end
    table.sort(candidates, function(a,b) return a.slot < b.slot end)
    for i,v in ipairs(candidates) do
      if v.name == m.active_workspace.name then
        local choice = candidates[(i - 1 + delta) % #candidates + 1]
        local dest = choice.slot == 0 and "name:" .. choice.name or
          (id == "main" and choice.slot or target(id,m,choice.slot))
        hl.dispatch(hl.dsp.focus({workspace=tostring(dest)}))
        return
      end
    end
  end
end

for _,row in ipairs({
  {"SUPER + TAB", "Next workspace", 1},
  {"SUPER + SHIFT + TAB", "Previous workspace", -1},
  {"SUPER + CTRL + TAB", "Former workspace", 0},
  {"SUPER + mouse_down", "Scroll active workspace forward", 1},
  {"SUPER + mouse_up", "Scroll active workspace backward", -1},
}) do
  local fn = P.cycle(row[3])
  o.bind_expressions[fn] = "o.projects.cycle(" .. row[3] .. ")"
  o.rebind(row[1], row[2], fn)
end

-- A slow application may finish starting after its project is put away.
-- Recognize only our own marker, following the pattern used by Omarchy's Steam rules.
o.window({tag="omarchy-project"}, {focus_on_activate=false})
hl.on("window.open", function(w)
  if not (w.pid and w.pid > 0 and w.workspace and w.monitor) then return end
  local file = io.open("/proc/" .. w.pid .. "/environ", "rb")
  if not file then return end
  local id = ("\0" .. (file:read(65536) or "")):match("%zOMARCHY_PROJECT_ID=([a-f0-9]+)%z")
  file:close()
  if not valid(id) then return end
  hl.dispatch(hl.dsp.window.tag({tag="+omarchy-project", window=w}))
  if group(w.workspace) ~= id and not w.workspace.special then
    local dest = last[id] and last[id][w.monitor.name] or target(id, w.monitor, 1)
    hl.dispatch(hl.dsp.window.move({window="address:" .. w.address, workspace=dest, follow=false}))
  end
end)

-- Quickshell builds that index workspaces by numeric ID conflate simultaneous
-- named workspaces. Publish just the bar's view, never app IDs or window titles.
local view = os.getenv("XDG_RUNTIME_DIR") .. "/omarchy-projects-workspaces"
local written, pending
local layouts = {}
local function publish()
  pending = false
  local rows = {}
  -- Keep both heads on the selected desktop when a dock or an activation
  -- request focuses an existing window from a different group.
  local focused = hl.get_active_monitor()
  if not focused then return end
  if not desktop then desktop = group(focused.active_workspace) end
  for _,m in ipairs(hl.get_monitors()) do
    if not m.is_mirror and m.active_workspace then
      local id, slot = group(m.active_workspace)
      if id == desktop then
        if slot then positions[m.name] = (slot - 1) % 10 + 1 end
      elseif positions[m.name] then
        display(m, desktop, positions[m.name])
        if focused.name ~= m.name then hl.dispatch(hl.dsp.focus({monitor=focused.name})) end
      end
    end
  end
  for _,m in ipairs(hl.get_monitors()) do
    local w = m.active_workspace
    if group(w) ~= "main" then
      local occupied = {}
      local prefix = w.name:match("^(proj%-.+%-)%d+$")
      for _,other in ipairs(hl.get_workspaces()) do
        local _, s = group(other)
        if s and other.name == prefix .. s and (other.windows or 0) > 0 then
          occupied[#occupied+1] = s
        end
      end
      local mode = layouts[w.name] or w.tiled_layout or "dwindle"
      rows[#rows+1] = table.concat({m.name,w.name,table.concat(occupied,","),mode},"\t")
    end
  end
  local text = table.concat(rows,"\n") .. "\n"
  if text == written then return end
  local file = io.open(view .. ".new", "w")
  if file then
    file:write(text)
    file:close()
    if os.rename(view .. ".new", view) then written = text end
  end
end
local function schedule()
  if pending then return end
  pending = true
  hl.timer(publish, {type="oneshot",timeout=16})
end
for _,event in ipairs({"workspace.active","workspace.removed","workspace.move_to_monitor",
                       "window.open","window.close","window.move_to_workspace",
                       "config.reloaded","monitor.added","monitor.removed"}) do
  hl.on(event, schedule)
end
schedule()

-- Omarchy's layout script accepts numeric IDs only. Let it keep handling the
-- main desktop and dispatch the same layout sequence to a named workspace here.
local function arrange(w, ws)
  if not ws or group(ws) == "main" then return end
  if layouts[ws.name] == "floating" then
    if not w.floating and (w.fullscreen or 0) == 0 then
      hl.dispatch(hl.dsp.window.tag({tag="+projects-floated", window=w}))
      hl.dispatch(hl.dsp.window.float({action="on", window=w}))
    end
  elseif o.has_tag(w,"projects-floated") then
    hl.dispatch(hl.dsp.window.tag({tag="-projects-floated", window=w}))
    hl.dispatch(hl.dsp.window.float({action="off", window=w}))
  end
end
function P.layout(back, monitor)
  return function()
    local m = monitor and hl.get_monitor(monitor) or hl.get_active_monitor()
    local w = m.active_workspace
    if not m.focused then hl.dispatch(hl.dsp.focus({monitor=m.name})) end
    if group(w) == "main" then
      hl.exec_cmd("omarchy-hyprland-workspace-layout-toggle" .. (back and " back" or ""))
      return
    end
    local next_mode = back and {dwindle="scrolling", scrolling="floating", floating="dwindle"}
                       or {dwindle="floating", floating="scrolling", scrolling="dwindle"}
    local mode = next_mode[layouts[w.name] or w.tiled_layout or "dwindle"] or "dwindle"
    local name = "name:" .. w.name
    layouts[w.name] = mode
    if mode ~= "floating" then hl.workspace_rule({workspace=name,layout=mode}) end
    for _,win in ipairs(hl.get_workspace_windows(name)) do arrange(win,w) end
    schedule()
  end
end
hl.on("window.open", function(w) arrange(w, w.workspace) end)
hl.on("window.move_to_workspace", function(w,ws)
  if group(ws) == "main" then return end
  local addr = "address:" .. w.address
  hl.timer(function()
    local win = hl.get_window(addr)
    if win then arrange(win,win.workspace) end
  end,{type="oneshot",timeout=10})
end)
for _,row in ipairs({{"SUPER + L",false},{"SUPER + ALT + L",true},{"XF86Display",false}}) do
  local fn = P.layout(row[2])
  o.bind_expressions[fn] = "o.projects.layout(" .. tostring(row[2]) .. ")"
  o.rebind(row[1], "Cycle workspace layout" .. (row[2] and " back" or ""), fn)
end

-- Scratchpads and consoles keep their familiar keys but get separate contents.
-- The stock qconsole creation hook continues to handle the main desktop.
function P.special(kind, move)
  return function()
    local m = hl.get_active_monitor()
    local id = group(m.active_workspace)
    local name = id == "main" and kind or "project-" .. id .. "-" .. kind
    if move then
      if hl.get_active_window() then
        hl.dispatch(hl.dsp.window.move({workspace="special:" .. name,follow=false}))
      end
      return
    end
    local open = m.active_special_workspace
    local seed = kind == "qconsole" and id ~= "main" and not hl.get_workspace("special:" .. name)
    hl.dispatch(hl.dsp.workspace.toggle_special(name))
    if seed and (not open or open.name ~= "special:" .. name) then
      hl.exec_cmd("omarchy-agent --pick")
    end
  end
end
for _,row in ipairs({
  {"SUPER + S", "Toggle scratchpad", "scratchpad", false},
  {"SUPER + ALT + S", "Move window to scratchpad", "scratchpad", true},
  {"SUPER + code:49", "Toggle Quake console", "qconsole", false},
  {"SUPER + SHIFT + code:49", "Move window to Quake console", "qconsole", true}
}) do
  local fn = P.special(row[3],row[4])
  o.bind_expressions[fn] = 'o.projects.special("' .. row[3] .. '",' .. tostring(row[4]) .. ')'
  o.rebind(row[1],row[2],fn)
end

-- Relative Hyprland selectors also include other projects. A project swipe
-- follows its own ten slots, including empty ones.
if _G.omarchy_default_gestures ~= false then
  for _,fingers in ipairs({3,4}) do
    for _,direction in ipairs({"left","right"}) do
      local delta = direction == "left" and -1 or 1
      hl.gesture({fingers=fingers,direction=direction,action="unset"})
      hl.gesture({fingers=fingers,direction=direction,action=function()
        local id, slot = group(hl.get_active_monitor().active_workspace)
        if id == "main" then
          local spec = {workspace=delta == 1 and "r+1" or "r-1"}
          hl.dispatch(fingers == 3 and hl.dsp.focus(spec) or hl.dsp.window.move(spec))
        else
          local dest = (slot - 1 + delta) % 10 + 1
          hl.dispatch(fingers == 3 and M.focus(dest) or M.move_window(dest))
        end
      end})
    end
  end
  hl.gesture({fingers=3,direction="up",action="unset"})
  hl.gesture({fingers=3,direction="up",action=P.special("qconsole",false)})
end

-- Omarchy renumbers a workspace moved to another monitor. A named workspace
-- instead carries its windows to the same slot, or the next free one there.
function P.transfer(direction)
  local ordinary = M.move_to_monitor(direction)
  return function()
    local src = hl.get_active_monitor()
    local id, slot = group(src.active_workspace)
    if id == "main" then
      if slot then hl.dispatch(ordinary) end
      return
    end
    local other = hl.get_monitor(direction)
    if not other or other.name == src.name or other.is_mirror then return end
    local windows = hl.get_workspace_windows("name:" .. src.active_workspace.name)
    for offset=0,9 do
      local n = (slot - 1 + offset) % 10 + 1
      local dest = target(id,other,n)
      local ws = hl.get_workspace(dest)
      if not ws or ws.is_empty then
        display(other,id,n)
        for _,w in ipairs(windows) do
          hl.dispatch(hl.dsp.window.move({window="address:" .. w.address,workspace=dest,follow=false}))
        end
        return
      end
    end
  end
end
for _,dir in ipairs({"left","right","up","down"}) do
  local letter = dir:sub(1,1)
  local fn = P.transfer(letter)
  o.bind_expressions[fn] = 'o.projects.transfer("' .. letter .. '")'
  o.rebind("SUPER + SHIFT + ALT + " .. dir:upper(), "Move workspace to " .. dir .. " monitor", fn)
end
