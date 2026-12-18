-- Fake two outputs and dispatchers. This test does not connect to Hyprland.
local function space(m, id)
  return {monitor=m, name=tostring(id),id=id,special=false,windows=0,tiled_layout="dwindle"}
end
local left = {name="TEST-1", block=0, focused=true}
local right = {name="TEST-2", block=1, focused=false}
left.active_workspace = space(left, 2)
right.active_workspace = space(right, 13)
local monitors = {left,right}
local focused = left
local work = {left.active_workspace,right.active_workspace}
local function monitor(name) return name and (name == left.name and left or right) or focused end
local function lookup(id)
  local name = tostring(id):gsub("^name:", "")
  for _,w in ipairs(work) do if w.name == name then return w end end
end
local noop = function() end
local timers = {}
local gestures = {}
local bindings = {}
o = {workspaces={},window=noop,bind_expressions={},rebind=function(k,d,fn) bindings[k]=fn end}
local M=o.workspaces
M.workspace_id=function(m,n) return 10*m.block+n end
M.move_to_monitor=function() return noop end
M.focus=function(slot)
  return function() hl.dispatch(hl.dsp.focus({workspace=tostring(M.workspace_id(focused,slot))})) end
end
hl = {env=noop,on=noop,get_monitors=function() return monitors end, get_monitor=monitor,
      get_active_monitor=function() return focused end, get_workspace=lookup,
      get_workspaces=function() return work end, dispatch=function(fn) fn() end,
      timer=function(fn) timers[#timers+1]=fn end,
      gesture=function(g) gestures[g.direction..g.fingers]=g.action end,
      dsp={workspace={toggle_special=function(name)
        return function() focused.panel=name end
      end}}}
hl.dsp.focus=function(spec)
  return function()
    if spec.monitor then
      focused.focused=false
      focused=monitor(spec.monitor)
      focused.focused=true
    end
    if spec.workspace then
      local w=lookup(spec.workspace)
      if not w then
        w=space(focused,tonumber(spec.workspace))
        w.name=spec.workspace:gsub("^name:","")
        work[#work+1]=w
      end
      focused.active_workspace=w
    end
  end
end
dofile("native/projects.lua")
local added = {}
o.bind = function(key, label, command)
  assert(not added[key] and not bindings[key])
  added[key] = command
end
o.projects.bind_facet("previous")
o.projects.bind_facet("previous")
o.projects.bind_facet("next")
o.projects.bind_facet("invalid")
assert(added["SUPER + Page_Up"]:find(" jump previous", 1, true))
assert(added["SUPER + Page_Down"]:find(" jump next", 1, true))
assert(added["SUPER + Page_Up"]:find('native/navigate" previous', 1, true))
assert(added["SUPER + Page_Down"]:find('native/navigate" next', 1, true))
local function view(id, a, b)
  o.projects.show(id, {["TEST-1"]=a,["TEST-2"]=b}, "TEST-1")
  assert(focused==left)
end
view("a",3,7)
assert(left.active_workspace.name=="proj-a-0-3" and right.active_workspace.name=="proj-a-1-7")
assert(M.workspace_id(right,10)=="name:proj-a-1-10")
M.focus(5)()
bindings["SUPER + TAB"]()
assert(focused.active_workspace.name=="proj-a-0-3")
bindings["SUPER + mouse_up"]()
assert(focused.active_workspace.name=="proj-a-0-5")
gestures.left3()
assert(focused.active_workspace.name=="proj-a-0-4")
bindings["SUPER + S"]()
assert(focused.panel=="project-a-scratchpad")
view("b",1,1)
bindings["SUPER + TAB"]()
assert(focused.active_workspace.name=="proj-b-0-1")
bindings["SUPER + S"]()
assert(focused.panel=="project-b-scratchpad")
view("main",2,3)
assert(left.active_workspace.id==2 and right.active_workspace.id==13)
assert(M.workspace_id(right,10)==20)
bindings["SUPER + S"]()
assert(focused.panel=="scratchpad")
local custom = space(right, nil)
custom.name = "custom-workspace"
work[#work+1] = custom
right.active_workspace = custom
view("a", 1, 2)
view("b", 3, 5)
view("main", 2, 1)
assert(right.active_workspace == custom and left.active_workspace.id == 2)
view("a", 1, 1)
custom.monitor = left
view("main", 2, 1)
assert(right.active_workspace.id == 11 and custom.monitor == left)
print("Two-output Lua navigation checks passed")
