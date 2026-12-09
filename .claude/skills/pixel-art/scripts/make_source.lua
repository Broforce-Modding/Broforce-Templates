-- aseprite --batch --script-param width=W --script-param height=H --script-param frames=N
--   --script-param layers=name=pattern,... [--script-param cells=c0;c1;...] [--script-param visible=name,...]
--   --script-param out=path.aseprite --script make_source.lua
-- One frame per cell: width and height are the asset's cell size, or a single image's size.
-- Layers go bottom to top. In a layer's pattern, {k} is the frame index from 0 and {c} that frame's cell; an
-- empty pattern gives an empty layer. A layer given as name@X:Y=pattern has its images placed X px right and Y px
-- down of the canvas's top-left. Only the layers named in visible show.
local function required(name)
  local v = app.params[name]
  if v == nil or v == "" then error("make_source.lua: missing --script-param " .. name) end
  return v
end

local w = tonumber(required("width"))
local h = tonumber(required("height"))
local n = tonumber(required("frames"))
local out = required("out")
local cells = {}
for c in string.gmatch(app.params.cells or "", "[^;]+") do cells[#cells + 1] = c end
local visible = {}
for v in string.gmatch(app.params.visible or "", "[^,]+") do visible[v] = true end
local s = Sprite(w, h, ColorMode.RGB)
while #s.frames < n do s:newEmptyFrame() end
local first = true
for spec in string.gmatch(required("layers"), "[^,]+") do
  local name, x, y, pattern = spec:match("^([^=@]+)@(-?%d+):(-?%d+)=(.*)$")
  if name == nil then
    name, pattern = spec:match("^(.-)=(.*)$")
    x, y = 0, 0
  end
  if name == nil then error("make_source.lua: a layer is name=pattern or name@X:Y=pattern, not " .. spec) end
  local layer
  if first then
    layer = s.layers[1]
    first = false
  else
    layer = s:newLayer()
  end
  layer.name = name
  if pattern ~= "" then
    for i = 1, n do
      local path = pattern:gsub("{k}", tostring(i - 1)):gsub("{c}", cells[i] or "")
      local image = Image{ fromFile = path }
      if image == nil then error("make_source.lua: cannot read " .. path) end
      s:newCel(layer, i, image, Point(tonumber(x), tonumber(y)))
    end
  end
  layer.isVisible = visible[name] == true
end
s:saveAs(out)
