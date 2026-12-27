#!/usr/bin/env python3
"""Write a tiny valid .rbxlx sample place used by tests, CI, and `roblox-qa check sample`."""
from __future__ import annotations

import os
from xml.sax.saxutils import escape

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "SampleGame.rbxlx")

SERVER_SRC = r'''-- Sample server script for roblox-qa.
local Players = game:GetService("Players")
local ReplicatedStorage = game:GetService("ReplicatedStorage")

local ping = ReplicatedStorage:FindFirstChild("Ping")
if not ping then
	ping = Instance.new("RemoteEvent")
	ping.Name = "Ping"
	ping.Parent = ReplicatedStorage
end

ping.OnServerEvent:Connect(function(player, msg)
	if typeof(msg) ~= "string" then
		return
	end
	if #msg > 80 then
		return
	end
	ping:FireClient(player, "pong:" .. msg)
end)

Players.PlayerAdded:Connect(function(player)
	print("sample join", player.Name)
end)
'''

CLIENT_SRC = r'''-- Sample client HUD with basic gamepad focus + Circle-to-close.
local Players = game:GetService("Players")
local GuiService = game:GetService("GuiService")
local UserInputService = game:GetService("UserInputService")
local player = Players.LocalPlayer
local pg = player:WaitForChild("PlayerGui")
local gui = pg:FindFirstChild("SampleHud")
if gui then
	local shop = gui:FindFirstChild("ShopButton", true)
	local panel = gui:FindFirstChild("ShopPanel", true)
	local close = gui:FindFirstChild("CloseButton", true)
	local function setOpen(open)
		if not panel then
			return
		end
		panel.Visible = open
		if open and close then
			GuiService.SelectedObject = close
		elseif shop then
			GuiService.SelectedObject = shop
		end
	end
	if shop and panel then
		shop.Activated:Connect(function()
			setOpen(not panel.Visible)
		end)
	end
	if close then
		close.Activated:Connect(function()
			setOpen(false)
		end)
	end
	UserInputService.InputBegan:Connect(function(input, _gp)
		if input.KeyCode == Enum.KeyCode.ButtonB and panel and panel.Visible then
			setOpen(false)
		end
	end)
end
'''


def prop_string(name, value):
    return f'<string name="{name}">{escape(value)}</string>'


def prop_protected(name, value):
    return f'<ProtectedString name="{name}"><![CDATA[{value}]]></ProtectedString>'


def item(cls, referent, props, children=""):
    return (
        f'<Item class="{cls}" referent="{referent}">\n'
        f"<Properties>\n{props}\n</Properties>\n"
        f"{children}"
        f"</Item>\n"
    )


def build():
    n = 0

    def ref():
        nonlocal n
        n += 1
        return "RBX%d" % n

    spawn = item(
        "SpawnLocation",
        ref(),
        "\n".join([
            prop_string("Name", "SpawnLocation"),
            '<bool name="Anchored">true</bool>',
            '<Vector3 name="Size"><X>12</X><Y>1</Y><Z>12</Z></Vector3>',
            '<CoordinateFrame name="CFrame"><X>0</X><Y>0.5</Y><Z>0</Z>'
            "<R00>1</R00><R01>0</R01><R02>0</R02>"
            "<R10>0</R10><R11>1</R11><R12>0</R12>"
            "<R20>0</R20><R21>0</R21><R22>1</R22></CoordinateFrame>",
        ]),
    )
    base = item(
        "Part",
        ref(),
        "\n".join([
            prop_string("Name", "Baseplate"),
            '<bool name="Anchored">true</bool>',
            '<Vector3 name="Size"><X>80</X><Y>1</Y><Z>80</Z></Vector3>',
            '<CoordinateFrame name="CFrame"><X>0</X><Y>0</Y><Z>0</Z>'
            "<R00>1</R00><R01>0</R01><R02>0</R02>"
            "<R10>0</R10><R11>1</R11><R12>0</R12>"
            "<R20>0</R20><R21>0</R21><R22>1</R22></CoordinateFrame>",
        ]),
    )
    workspace = item("Workspace", ref(), prop_string("Name", "Workspace"), spawn + base)

    ping = item("RemoteEvent", ref(), prop_string("Name", "Ping"))
    rs = item("ReplicatedStorage", ref(), prop_string("Name", "ReplicatedStorage"), ping)

    server = item(
        "Script",
        ref(),
        prop_string("Name", "SampleServer") + "\n" + prop_protected("Source", SERVER_SRC),
    )
    sss = item("ServerScriptService", ref(), prop_string("Name", "ServerScriptService"), server)

    title = item(
        "TextLabel",
        ref(),
        "\n".join([
            prop_string("Name", "Title"),
            prop_string("Text", "Sample Game"),
            '<bool name="Visible">true</bool>',
            '<UDim2 name="Position"><XS>0</XS><XO>16</XO><YS>0</YS><YO>16</YO></UDim2>',
            '<UDim2 name="Size"><XS>0</XS><XO>220</XO><YS>0</YS><YO>36</YO></UDim2>',
            '<int name="ZIndex">1</int>',
        ]),
    )
    shop_btn = item(
        "TextButton",
        ref(),
        "\n".join([
            prop_string("Name", "ShopButton"),
            prop_string("Text", "Shop"),
            '<bool name="Visible">true</bool>',
            '<bool name="Active">true</bool>',
            '<bool name="Selectable">true</bool>',
            '<UDim2 name="Position"><XS>0</XS><XO>16</XO><YS>0</YS><YO>60</YO></UDim2>',
            '<UDim2 name="Size"><XS>0</XS><XO>120</XO><YS>0</YS><YO>44</YO></UDim2>',
        ]),
    )
    close_btn = item(
        "TextButton",
        ref(),
        "\n".join([
            prop_string("Name", "CloseButton"),
            prop_string("Text", "Close"),
            '<bool name="Visible">true</bool>',
            '<bool name="Active">true</bool>',
            '<bool name="Selectable">true</bool>',
            '<UDim2 name="Position"><XS>0</XS><XO>8</XO><YS>0</YS><YO>8</YO></UDim2>',
            '<UDim2 name="Size"><XS>0</XS><XO>80</XO><YS>0</YS><YO>36</YO></UDim2>',
        ]),
    )
    panel = item(
        "Frame",
        ref(),
        "\n".join([
            prop_string("Name", "ShopPanel"),
            '<bool name="Visible">false</bool>',
            '<UDim2 name="Position"><XS>0.5</XS><XO>-140</XO><YS>0.5</YS><YO>-90</YO></UDim2>',
            '<UDim2 name="Size"><XS>0</XS><XO>280</XO><YS>0</YS><YO>180</YO></UDim2>',
        ]),
        close_btn,
    )
    hud = item(
        "ScreenGui",
        ref(),
        "\n".join([
            prop_string("Name", "SampleHud"),
            '<bool name="ResetOnSpawn">false</bool>',
            '<bool name="IgnoreGuiInset">false</bool>',
        ]),
        title + shop_btn + panel,
    )
    starter_gui = item("StarterGui", ref(), prop_string("Name", "StarterGui"), hud)

    client = item(
        "LocalScript",
        ref(),
        prop_string("Name", "SampleClient") + "\n" + prop_protected("Source", CLIENT_SRC),
    )
    sps = item("StarterPlayerScripts", ref(), prop_string("Name", "StarterPlayerScripts"), client)
    starter_player = item("StarterPlayer", ref(), prop_string("Name", "StarterPlayer"), sps)

    lighting = item("Lighting", ref(), prop_string("Name", "Lighting"))
    sssg = item("ServerStorage", ref(), prop_string("Name", "ServerStorage"))

    xml = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<roblox xmlns:xmime="http://www.w3.org/2005/05/xmlmime" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
        'xsi:noNamespaceSchemaLocation="http://www.roblox.com/roblox.xsd" version="4">\n'
        + workspace + rs + sss + starter_gui + starter_player + lighting + sssg
        + "</roblox>\n"
    )
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(xml)
    return OUT


if __name__ == "__main__":
    print(build())
