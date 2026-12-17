pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import Quickshell.Hyprland
import qs.Ui
import qs.Commons
import qs.Commons as Commons

BarWidget {
  id: root
  moduleName: "io.github.ancelik.facets"
  implicitWidth: root.vertical ? root.barSize : button.implicitWidth + numbers.implicitWidth
  implicitHeight: root.vertical ? button.implicitHeight + numbers.implicitHeight : root.barSize
  function refreshLayout() { numbers.refresh() }

  property bool popupOpen: false
  property bool archived: false
  property var records: []
  property var availableThemes: []
  function syncStyles() {
    if (root.bar && records.some(r => r.running))
      Quickshell.execDetached(["/usr/bin/python", "-EsB", helper, "style"])
  }
  Timer {
    id: refreshStyle
    interval: 600
    onTriggered: root.syncStyles()
  }
  Commons.WatchedFile {
    path: Quickshell.env("HOME") + "/.config/omarchy/shell.toml"
    onTextChanged: refreshStyle.restart()
  }
  Commons.WatchedFile {
    path: Quickshell.env("HOME") + "/.local/state/omarchy/current/theme.generation"
    onTextChanged: refreshStyle.restart()
  }
  property string failure: ""
  property string opening: ""
  readonly property var monitor: root.QsWindow.window?.screen
    ? Hyprland.monitorFor(root.QsWindow.window.screen) : Hyprland.focusedMonitor
  Commons.WatchedFile {
    id: views
    path: Quickshell.env("XDG_RUNTIME_DIR") + "/omarchy-projects-workspaces"
  }
  property string workspace: {
    let row = views.text.split("\n").find(line => line.startsWith(monitor?.name + "\t"))
    return row ? row.split("\t")[1] : ""
  }
  readonly property var current: records.find(r => workspace.startsWith("proj-" + r.id + "-")) || null
  readonly property bool busy: request.running
  readonly property color ink: Commons.Color.popups.text
  readonly property string helper: decodeURIComponent(String(Qt.resolvedUrl("projects.py")).replace(/^file:\/\//, ""))

  Commons.Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  function close() { popupOpen = false }
  function refresh() {
    if (root.bar && !busy) call("list", {})
  }
  function showEditor(row) {
    close()
    Qt.callLater(() => editor.edit(row))
  }
  function call(action, payload) {
    if (busy) return
    failure = ""
    if (action === "home" || action === "open") close()
    request.action = action
    opening = action === "open" ? payload.id : ""
    request.command = ["/usr/bin/python", "-EsB", helper, action, JSON.stringify(payload)]
    request.running = true
  }
  function applyResult(raw) {
    opening = ""
    let response = null
    try { response = JSON.parse(raw) } catch (_) {}
    if (request.action === "preview" && typeof response?.png === "string"
        && response.png.length < 410000 && response.png.startsWith("iVBORw0KGgo")) {
      editor.acceptPreview(response.png)
      return
    }
    if (!response || !Array.isArray(response.items)) {
      failure = response?.error || "failed"
      if (!editor.visible && request.action !== "list") root.popupOpen = true
      return
    }
    availableThemes = response.themes || []
    records = response.items
    if (request.action === "list") return
    editor.hide()
    if (request.action === "open" || request.action === "home") close()
    else {
      archived = false
      Qt.callLater(() => { if (root.bar) root.popupOpen = true })
    }
    Qt.callLater(() => root.broadcast("refresh"))
  }
  // Keyboard navigation starts facets outside this widget's request process.
  Commons.WatchedFile {
    path: Quickshell.env("XDG_RUNTIME_DIR") + "/omarchy-projects/current"
    onTextChanged: Qt.callLater(root.refresh)
  }
  Component.onCompleted: {
    Qt.callLater(refresh)
    refreshStyle.restart()
  }
  onPopupOpenChanged: if (popupOpen && !failure) refresh()

  Process {
    id: request
    property string action
    stdout: StdioCollector { onStreamFinished: root.applyResult(text) }
  }

  Editor {
    id: editor
    themes: root.availableThemes
    busy: root.busy
    onSubmit: (action, payload) => root.call(action, payload)
  }
  onFailureChanged: editor.errorMessage = failure ? strings.t(failure) : ""

  component Label: Text {
    textFormat: Text.PlainText
    color: root.ink
    font.family: Style.font.family
    font.pixelSize: Style.font.body
    elide: Text.ElideRight
  }

  component Badge: Rectangle {
    required property var record
    color: record?.color || Commons.Color.accent
    radius: Math.min(height / 4, Style.space(5))
    Label {
      anchors.centerIn: parent
      visible: logo.status !== Image.Ready
      font.pixelSize: Math.max(8, Math.round(parent.height * 0.43))
      font.bold: true
      color: Util.luminance(parent.color) > 0.18 ? "#101217" : "#ffffff"
      text: {
        const words = (parent.record?.name || "").trim().split(/\s+/)
        if (!words[0]) return ""
        return String(Array.from(words[0])[0] + (words.length > 1 ? Array.from(words[words.length-1])[0] : "")).toUpperCase()
      }
    }
    Image {
      id: logo
      anchors.fill: parent
      anchors.margins: Style.space(2)
      source: parent.record?.logo?.startsWith("file:///") ? parent.record.logo : ""
      sourceSize: Qt.size(96, 96)
      fillMode: Image.PreserveAspectFit
    }
  }

  WidgetButton {
    id: button
    anchors.left: parent.left
    anchors.top: parent.top
    width: implicitWidth
    height: implicitHeight
    bar: root.bar
    text: "󰌨"
    labelVisible: !root.current
    fixedWidth: root.vertical ? root.barSize : Style.bar.iconSlot
    fixedHeight: root.vertical ? Style.bar.iconSlot : root.barSize
    tooltipText: strings.t("title")
    onPressed: mouseButton => {
      if (mouseButton === Qt.LeftButton || mouseButton === Qt.RightButton) {
        root.archived = false
        root.failure = ""
        root.popupOpen = !root.popupOpen
      }
    }
    Badge {
      anchors.centerIn: parent
      visible: !!root.current
      record: root.current
      height: Math.min(parent.height - 4, parent.width - 4, Style.space(21))
      width: height
      scale: button.pressScale
    }
  }

  Workspaces {
    id: numbers
    bar: root.bar
    moduleName: root.moduleName
    fixedEdge: root.fixedEdge
    underFullscreen: root.underFullscreen
    x: root.vertical ? 0 : button.width
    y: root.vertical ? button.height : 0
    width: implicitWidth
    height: implicitHeight
  }

  PopupCard {
    id: popup
    anchorItem: button
    bar: root.bar
    owner: root
    open: root.popupOpen
    contentWidth: popup.fittedContentWidth(Style.space(354))
    contentHeight: popup.fittedContentHeight(body.implicitHeight)
    Column {
      id: body
      width: parent.width
      spacing: Style.spacing.rowGap

      RowLayout {
        width: parent.width
        Label {
          Layout.fillWidth: true
          text: strings.t(root.archived ? "archived" : "title")
          font.pixelSize: Style.font.title
          font.bold: true
        }
        Button {
          text: strings.t(root.archived ? "back" : "new")
          iconText: root.archived ? "" : "󰐕"
          bordered: true
          foreground: root.ink
          enabled: !root.busy
          onClicked: root.archived ? root.archived = false : root.showEditor(null)
        }
      }
      Label {
        width: parent.width
        text: root.failure ? strings.t(root.failure) : strings.t("hint")
        wrapMode: Text.WordWrap
        font.pixelSize: Style.font.bodySmall
        color: root.failure ? Commons.Color.urgent : Util.alpha(root.ink, 0.74)
      }
      PanelSeparator { foreground: root.ink }
      Button {
        visible: !root.archived
        width: parent.width
        foreground: root.ink
        text: strings.t("home")
        iconText: "󰚡"
        leftAlign: true
        selected: !root.current
        enabled: !root.busy
        onClicked: root.current ? root.call("home", {}) : root.close()
      }
      Flickable {
        id: list
        width: parent.width
        height: Math.min(rows.implicitHeight, Math.max(Style.space(60),
          Math.min(Style.space(330), popup.availableCardHeight - Style.space(240))))
        contentWidth: width
        contentHeight: rows.implicitHeight
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        Column {
          id: rows
          width: parent.width
          spacing: Style.space(3)
          Repeater {
            model: root.records.filter(r => r.archived === root.archived)
            RowLayout {
              id: row
              required property var modelData
              readonly property bool active: root.current?.id === modelData.id
              width: rows.width
              spacing: Style.space(3)
              Button {
                id: project
                Layout.fillWidth: true
                Layout.preferredHeight: Style.space(47)
                foreground: root.ink
                selected: row.active
                enabled: !root.busy && !root.archived
                Accessible.name: row.modelData.name
                onClicked: row.active && row.modelData.running ? root.close() : root.call("open", {id: row.modelData.id})
                RowLayout {
                  anchors.fill: parent
                  anchors.leftMargin: Style.space(6)
                  anchors.rightMargin: Style.space(7)
                  spacing: Style.space(10)
                  Badge {
                    Layout.preferredWidth: Style.space(30)
                    Layout.preferredHeight: Style.space(30)
                    record: row.modelData
                  }
                  Label {
                    Layout.fillWidth: true
                    text: row.modelData.name
                    font.bold: row.active
                  }
                  Label {
                    visible: !root.archived
                    font.pixelSize: Style.font.bodySmall
                    color: row.active || row.modelData.running ? Commons.Color.accent : Util.alpha(root.ink, 0.62)
                    text: strings.t(root.opening === row.modelData.id ? "starting" :
                      row.active ? "current" : row.modelData.running ? "running" : "open")
                  }
                }
              }
              Button {
                foreground: root.ink
                enabled: !root.busy
                text: root.archived ? strings.t("restore") : ""
                iconText: root.archived ? "" : "󰲶"
                tooltipText: root.archived ? "" : strings.t("edit")
                onClicked: root.archived ? root.call("restore", {id: row.modelData.id}) : root.showEditor(row.modelData)
              }
            }
          }
        }
      }
      Button {
        width: parent.width
        visible: !root.archived && root.records.some(r => r.archived)
        foreground: root.ink
        leftAlign: true
        text: strings.t("archived")
        iconText: "󱈎"
        onClicked: root.archived = true
      }
    }
  }
}
