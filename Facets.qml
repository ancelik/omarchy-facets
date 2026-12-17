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
    request.command = ["/usr/bin/python", "-EsB", helper, action, JSON.stringify(payload)]
    request.running = true
  }
  function applyResult(raw) {
    let response = null
    try { response = JSON.parse(raw) } catch (_) {}
    if (request.action === "preview" && typeof response?.png === "string"
        && response.png.length < 410000 && response.png.startsWith("iVBORw0KGgo")) {
      editor.acceptPreview(response.png)
      return
    }
    if (request.action === "remove" && response?.error === "removeRunningWarning") {
      editor.warnRunning()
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
  onArchivedChanged: list.contentY = 0
  onPopupOpenChanged: {
    if (popupOpen) {
      list.contentY = 0
      if (!failure) refresh()
    }
  }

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
    labelVisible: false
    hasVisualContent: true
    fixedWidth: root.vertical ? root.barSize : trigger.implicitWidth + Style.space(14)
    fixedHeight: root.vertical ? Style.bar.iconSlot : root.barSize
    tooltipText: root.popupOpen ? "" : strings.t("title")
    Accessible.role: Accessible.Button
    Accessible.name: activeName.text
    Accessible.expanded: root.popupOpen
    Accessible.onPressAction: button.triggerPress(Qt.LeftButton)
    onPressed: mouseButton => {
      if (mouseButton !== Qt.LeftButton && mouseButton !== Qt.RightButton) return
      if (root.popupOpen) {
        root.close()
        return
      }
      root.archived = false
      root.failure = ""
      root.popupOpen = true
    }

    Row {
      id: trigger
      anchors.centerIn: parent
      spacing: Style.space(5)
      scale: button.pressScale
      layoutDirection: Commons.I18n.rightToLeft ? Qt.RightToLeft : Qt.LeftToRight

      Label {
        anchors.verticalCenter: parent.verticalCenter
        visible: !root.current
        text: "󰌨"
        color: button.foreground
        font.family: button.fontFamily
        font.pixelSize: button.fontSize
      }
      Badge {
        anchors.verticalCenter: parent.verticalCenter
        visible: !!root.current
        record: root.current
        height: Math.min(root.barSize - 4, Style.space(19))
        width: height
      }
      Label {
        id: activeName
        anchors.verticalCenter: parent.verticalCenter
        visible: !root.vertical
        text: root.current ? root.current.name : strings.t("home")
        width: Math.min(implicitWidth, Style.space(126))
        color: button.foreground
        font.family: button.fontFamily
        font.pixelSize: button.fontSize
      }
      Label {
        anchors.verticalCenter: parent.verticalCenter
        visible: !root.vertical
        text: "󰅀"
        rotation: root.popupOpen !== (root.bar?.position === "bottom") ? 180 : 0
        color: root.popupOpen ? Commons.Color.accent : button.foreground
        font.family: button.fontFamily
        font.pixelSize: button.fontSize
      }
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
    margin: Style.space(4)
    padding: Style.space(6)
    contentWidth: popup.fittedContentWidth(Style.space(272))
    contentHeight: popup.fittedContentHeight(body.implicitHeight, Style.space(386))

    Flickable {
      id: list
      anchors.fill: parent
      contentWidth: width
      contentHeight: body.implicitHeight
      interactive: contentHeight > height
      boundsBehavior: Flickable.StopAtBounds
      clip: true
      WheelScroll { flickable: list; stepHeight: Style.space(36) }

      Column {
        id: body
        width: list.width
        spacing: Style.space(2)

        Label {
          visible: !!root.failure
          width: parent.width
          text: root.failure ? strings.t(root.failure) : ""
          wrapMode: Text.WordWrap
          font.pixelSize: Style.font.bodySmall
          color: Commons.Color.urgent
        }
        Button {
          width: parent.width
          visible: root.archived
          leftAlign: true
          foreground: root.ink
          iconText: Commons.I18n.rightToLeft ? "󰅂" : "󰅁"
          text: strings.t("back")
          onClicked: root.archived = false
        }
        Repeater {
          model: {
            const items = root.records.filter(r => r.archived === root.archived)
            if (!root.archived) items.unshift({ id: "main", name: strings.t("home") })
            return items
          }
          RowLayout {
            id: row
            required property var modelData
            readonly property bool main: modelData.id === "main"
            readonly property bool active: main ? !root.current : root.current?.id === modelData.id
            readonly property bool running: !!modelData.running
            width: body.width
            spacing: Style.space(2)

            Button {
              id: choice
              Layout.fillWidth: true
              Layout.preferredHeight: Style.space(35)
              foreground: root.ink
              selected: row.active
              enabled: !root.busy && !root.archived
              Accessible.name: row.modelData.name
              Accessible.description: row.active ? strings.t("current") : row.running ? strings.t("running") : ""
              tooltipText: row.running && !row.active ? strings.t("running") : ""
              onClicked: {
                if (row.active && (row.main || row.running)) root.close()
                else if (row.main) root.call("home", {})
                else root.call("open", {id: row.modelData.id})
              }

              RowLayout {
                anchors.fill: parent
                anchors.leftMargin: Style.space(6)
                anchors.rightMargin: Style.space(8)
                spacing: Style.space(9)
                Label {
                  visible: row.main
                  Layout.preferredWidth: Style.space(23)
                  horizontalAlignment: Text.AlignHCenter
                  font.pixelSize: Style.font.icon
                  text: "󰚡"
                }
                Badge {
                  visible: !row.main
                  Layout.preferredWidth: Style.space(23)
                  Layout.preferredHeight: Style.space(23)
                  record: row.modelData
                }
                Label {
                  Layout.fillWidth: true
                  Layout.minimumWidth: 0
                  text: row.modelData.name
                  font.bold: row.active
                }
                Label {
                  visible: row.active
                  text: "✓"
                  font.bold: true
                  color: Commons.Color.accent
                }
                Rectangle {
                  visible: row.running && !row.active && !root.archived
                  implicitWidth: Style.space(6)
                  implicitHeight: implicitWidth
                  radius: width / 2
                  color: Commons.Color.accent
                }
              }
            }
            Button {
              visible: !row.main
              foreground: root.ink
              enabled: !root.busy
              text: root.archived ? strings.t("restore") : ""
              iconText: root.archived ? "" : "󰲶"
              Accessible.name: root.archived ? strings.t("restore") : strings.t("edit")
              tooltipText: root.archived ? "" : strings.t("edit")
              onClicked: root.archived ? root.call("restore", {id: row.modelData.id}) : root.showEditor(row.modelData)
            }
          }
        }
        PanelSeparator { visible: !root.archived; foreground: root.ink }
        Button {
          width: parent.width
          visible: !root.archived
          text: strings.t("new")
          iconText: "󰐕"
          leftAlign: true
          foreground: root.ink
          enabled: !root.busy
          onClicked: root.showEditor(null)
        }
        Button {
          width: parent.width
          visible: !root.archived && root.records.some(r => r.archived)
          foreground: root.ink
          leftAlign: true
          text: strings.t("removed")
          iconText: "󱈎"
          onClicked: root.archived = true
        }
      }
    }
  }
}
