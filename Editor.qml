pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import QtQuick.Dialogs as Dialogs
import qs.Commons
import qs.Commons as Commons
import qs.Ui

Window {
  id: root

  property bool busy: false
  property string errorMessage: ""
  property var themes: []
  signal submit(string action, var payload)

  property var original: null
  property string logo: ""
  property string pendingLogo: ""
  property string preview: ""
  function acceptPreview(png) {
    logo = pendingLogo
    preview = "data:image/png;base64," + png
  }
  property bool confirming: false
  readonly property string hex: hexField.acceptableInput
    ? "#" + hexField.text.replace("#", "").toUpperCase() : ""
  readonly property bool canSave: !busy && !confirming && !!nameField.text.trim() && !!hex
  readonly property int padding: Style.spacing.panelPadding
  readonly property color ink: Commons.Color.popups.text
  readonly property string defaultColor: "#" + String(Commons.Color.accent).slice(-6).toUpperCase()

  function edit(record) {
    if (busy || picker.visible) return
    original = record || null
    confirming = false
    errorMessage = ""
    nameField.text = record ? record.name : ""
    hexField.text = record ? record.color : defaultColor
    themePicker.value = record && record.theme ? record.theme : ""
    logo = record && record.logo ? record.logo : ""
    pendingLogo = ""
    preview = logo.startsWith("file:///") ? logo : ""
    show()
    requestActivate()
    nameField.forceActiveFocus()
    nameField.selectAll()
  }

  function save() {
    if (!canSave) return
    errorMessage = ""
    const payload = { id: original ? original.id : "", name: nameField.text.trim(),
                      color: hex, logo: logo }
    // A native theme choice may have landed while this editor was open.
    if (!original || themePicker.value !== original.theme) payload.theme = themePicker.value
    submit("save", payload)
  }

  function warnRunning() {
    if (!original || !confirming) return
    original = Object.assign({}, original, { running: true })
    cancel.forceActiveFocus()
  }

  function back() {
    if (busy) return
    if (!confirming) {
      hide()
      return
    }
    errorMessage = ""
    confirming = false
    nameField.forceActiveFocus()
  }

  function initials(name) {
    const words = name.trim().split(/\s+/)
    if (!words[0]) return "+"
    const last = words.length > 1 ? Array.from(words[words.length - 1])[0] : ""
    return String(Array.from(words[0])[0] + last).toUpperCase()
  }

  visible: false
  transientParent: null
  title: strings.t(confirming ? "remove" : original ? "edit" : "new")
  color: Commons.Color.popups.background
  minimumWidth: Style.space(460)
  maximumWidth: minimumWidth
  width: minimumWidth
  minimumHeight: form.implicitHeight + padding * 2
  maximumHeight: minimumHeight
  height: minimumHeight
  onClosing: function(event) {
    event.accepted = false
    if (!busy) hide()
  }

  Commons.Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  Shortcut {
    sequence: "Escape"
    enabled: root.active && !picker.visible && !themePicker.popupOpen && !root.busy
    onActivated: root.back()
  }

  Dialogs.FileDialog {
    id: picker
    title: strings.t("choose")
    fileMode: Dialogs.FileDialog.OpenFile
    nameFilters: [strings.t("files") + " (*.png *.jpg *.jpeg *.webp *.PNG *.JPG *.JPEG *.WEBP)"]
    onAccepted: {
      const url = selectedFile.toString()
      if (!/^file:\/\/\/[^?#]+\.(png|jpe?g|webp)$/i.test(url)) {
        root.errorMessage = strings.t("badLogo")
        return
      }
      root.errorMessage = ""
      root.pendingLogo = url
      root.submit("preview", {logo: url})
    }
  }

  component Label: Text {
    textFormat: Text.PlainText
    font.family: Style.font.family
    font.pixelSize: Style.font.body
    color: Commons.Color.popups.text
  }

  component ActionButton: Button {
    foreground: Commons.Color.popups.text
    focusable: true
    opacity: enabled ? 1 : 0.45
  }

  ColumnLayout {
    id: form
    anchors.fill: parent
    anchors.margins: root.padding
    LayoutMirroring.enabled: Commons.I18n.rightToLeft
    LayoutMirroring.childrenInherit: true
    enabled: !root.busy
    spacing: Style.spacing.panelGap

    Label {
      text: root.title
      font.pixelSize: Style.font.heading
      font.bold: true
    }

    StackLayout {
      Layout.fillWidth: true
      currentIndex: root.confirming ? 1 : 0

      ColumnLayout {
        spacing: Style.spacing.labelGap

        Label { text: strings.t("name") }
        TextField {
          id: nameField
          Layout.fillWidth: true
          foreground: root.ink
          maximumLength: 40
          Accessible.name: strings.t("name")
          onAccepted: root.save()
        }

        Label {
          Layout.topMargin: Style.spacing.rowGap
          text: strings.t("theme")
        }
        Dropdown {
          id: themePicker
          Layout.fillWidth: true
          showLabel: false
          Accessible.role: Accessible.ComboBox
          Accessible.name: strings.t("theme")
          Accessible.description: currentLabel()
          popupRowHeight: Style.space(23)
          options: {
            const choices = [{ value: "", label: strings.t("follow") }]
            for (const slug of root.themes) {
              if (typeof slug !== "string" || !/^[a-z0-9_-]+$/.test(slug)) continue
              const words = slug.split(/[-_]+/).filter(Boolean)
              const label = words.map(word => word[0].toUpperCase() + word.slice(1)).join(" ")
              choices.push({ value: slug, label: label || slug })
            }
            return choices
          }
        }

        RowLayout {
          Layout.topMargin: Style.spacing.rowGap
          spacing: Style.spacing.panelGap
          Rectangle {
            Layout.preferredWidth: Style.space(58)
            Layout.preferredHeight: Style.space(58)
            radius: Style.cornerRadius
            color: root.hex || Commons.Color.accent

            Label {
              anchors.centerIn: parent
              visible: image.status !== Image.Ready
              text: root.initials(nameField.text)
              color: Util.luminance(parent.color) > 0.18 ? "black" : "white"
              font.pixelSize: Style.font.display
              font.bold: true
            }
            Image {
              id: image
              anchors.fill: parent
              anchors.margins: Style.space(4)
              source: root.preview
              sourceSize: Qt.size(160, 160)
              fillMode: Image.PreserveAspectFit
              asynchronous: true
              cache: false
            }
          }
          ColumnLayout {
            spacing: Style.spacing.labelGap
            Label { text: strings.t("logo") }
            RowLayout {
              spacing: Style.spacing.controlGap
              ActionButton {
                bordered: true
                text: strings.t("choose")
                onClicked: picker.open()
              }
              ActionButton {
                enabled: root.logo !== ""
                text: strings.t("clear")
                onClicked: {
                  root.errorMessage = ""
                  root.logo = ""
                  root.preview = ""
                }
              }
            }
          }
        }

        Label {
          Layout.topMargin: Style.spacing.rowGap
          text: strings.t("color")
        }
        RowLayout {
          Layout.fillWidth: true
          spacing: Style.space(4)
          Repeater {
            model: [root.defaultColor, "#E66A77", "#F29454", "#E6BB58",
                    "#56BC8D", "#3FBACA", "#A380E6", "#DB75BB"]
            ActionButton {
              id: swatch
              required property string modelData
              Layout.fillWidth: true
              Layout.preferredHeight: Style.space(34)
              Layout.preferredWidth: Style.space(34)
              Accessible.name: modelData
              selected: root.hex === modelData
              onClicked: hexField.text = modelData
              Rectangle {
                anchors.centerIn: parent
                width: Style.space(22)
                height: width
                radius: width / 2
                color: swatch.modelData
                Rectangle {
                  visible: swatch.selected
                  anchors.centerIn: parent
                  width: Style.space(8)
                  height: width
                  radius: width / 2
                  color: Util.luminance(parent.color) > 0.18 ? "black" : "white"
                }
              }
            }
          }
          TextField {
            id: hexField
            Layout.leftMargin: Style.spacing.controlGap
            Layout.preferredWidth: Style.space(104)
            foreground: acceptableInput ? root.ink : Commons.Color.urgent
            horizontalAlignment: TextInput.AlignHCenter
            placeholderText: "#RRGGBB"
            Accessible.name: strings.t("color")
            validator: RegularExpressionValidator { regularExpression: /#?[0-9a-fA-F]{6}/ }
            onAccepted: root.save()
          }
        }
      }

      ColumnLayout {
        spacing: Style.spacing.panelGap
        Item { Layout.fillHeight: true }
        Label {
          Layout.fillWidth: true
          text: root.original ? root.original.name : ""
          font.pixelSize: Style.font.title
          font.bold: true
          wrapMode: Text.Wrap
        }
        Label {
          Layout.fillWidth: true
          text: strings.t(root.original?.running ? "removeRunningWarning" : "removeWarning")
          wrapMode: Text.Wrap
        }
        Item { Layout.fillHeight: true }
      }
    }

    Label {
      Layout.fillWidth: true
      visible: root.errorMessage !== ""
      text: root.errorMessage
      wrapMode: Text.Wrap
      color: Commons.Color.urgent
    }
    PanelSeparator { Layout.fillWidth: true; foreground: root.ink }
    RowLayout {
      Layout.fillWidth: true
      spacing: Style.spacing.controlGap
      ActionButton {
        visible: !!root.original && !root.confirming
        text: strings.t("remove")
        onClicked: {
          root.errorMessage = ""
          root.confirming = true
          cancel.forceActiveFocus()
        }
      }
      Item { Layout.fillWidth: true }
      ActionButton {
        id: cancel
        text: strings.t(root.confirming ? "back" : "cancel")
        onClicked: root.back()
      }
      ActionButton {
        text: strings.t(root.confirming ? "remove" : "save")
        enabled: root.confirming ? !!root.original : root.canSave
        selected: true
        bordered: true
        accent: root.confirming ? Commons.Color.urgent : Commons.Color.accent
        onClicked: {
          if (root.confirming) root.submit("remove", { id: root.original.id, running: !!root.original.running })
          else root.save()
        }
      }
    }
  }
}
