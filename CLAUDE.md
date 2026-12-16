# CLAUDE.md — 開発の引き継ぎ(新しいチャットで最初に読む)

Image Viewer: 画像の閲覧・グループ分け・一括リネーム・一括編集・PDF 書き出しをまとめた Windows 用デスクトップアプリ
(Python 3.11+ / PySide6 / Pillow / pillow-heif / piexif / pypdf)。使い方は [README.md](README.md)、経過は [docs/history.md](docs/history.md)、変更点は [CHANGELOG.md](CHANGELOG.md)。

## 構成(imgviewer/)

| ファイル | 役割 |
|---|---|
| `mainwindow.py` | メイン画面。アクションは `_build_actions` の `d(id, 文字, アイコン名, 処理, キー, 説明)`、メニューは `_build_menu` |
| `panes.py` | 下部のフォルダ一覧(タブ・フォルダの木 `FolderTree`・表示形式・サブフォルダの行 `FOLDER_ROLE`・戻る/進むはタブごと)、サムネイル生成 `ThumbService`。置き場所は `MainWindow.set_strip_side`(下/左/右) |
| `groupboard.py` / `groups.py` | グループのカード画面(横/縦並び、子は親カードの `kids` に縦に。一覧は `fit_aspect`: 枠を写真の縦横比にして表示の大きさで描き直す・大きいときは `ThumbService.get_big`・幅いっぱいは meta `fit`)/ グループ情報の保存(`%APPDATA%\ImageViewerApp\groups.json`。親子は meta の `parent`、全体設定は `extra`)。元に戻すは `GroupStore.save` が直前の状態を自動で積む(表示の設定は対象外。ファイルを動かす処理は `store.quiet()` で囲む) |
| `labels.py` / `label_widgets.py` | 色タグ・星の保存(`labels.json`、`MainWindow.labels`)/ 情報欄の星・色をクリックする欄。一覧の描画・絞り込みは `panes.py`(`_compose`・`set_filter`) |
| `dialogs.py` / `rename.py` / `ops.py` | 一括リネーム・編集パネル / 名前の組み立て / 画像の編集・メタデータ |
| `video.py` / `searchdialog.py` | 動画のサムネイル(`FrameGrabber`、QtMultimedia を初めて動画が来たときに読む)・再生(`VideoPanel`)/ フォルダをまたいだ検索(別スレッド) |
| `photomap.py` | 複数の撮影場所: 地図ページ(Leaflet + Esri。OSM 本家・CARTO は file:// から断られる)/ KML(Google マイマップ用) |
| `xmp.py` / `photoextras.py` | 評価・色タグの XMP(JPEG の APP1 だけ書き換え、ほかは .xmp。オレンジ⇔Yellow)/ GPS・地図の URL・色の分布 |
| `sidebyside.py` / `cull.py` | 並べて比べる(ズームは「全体表示に対する倍率」と「画像に対する中心の割合」で連動)/ ふるい分け |
| `shotinfo.py` / `editpresets.py` | 撮影日・カメラ(EXIF、更新時刻ごとにキャッシュ)/ 一括編集の設定(見た目・メタ・保存方法。古い形式も読む) |
| `helpmark.py` / `helptexts.py` | ヘルプマーク(丸に ?。ホバーで即説明)。`help_label(項目名, 説明)` / `with_help(部品, 説明)`(レイアウトを返す。部品を移さないので丸いボタンの連動が切れない)/ 説明文は画面ごとの辞書 |
| `geometry.py` | ゆがみ補正(角度・縦横のあおり・レンズ)。逆写像をまとめて MESH 変形 1 回。`crop_scale` で角を切る拡大率 |
| `slideshow.py` | スライドショー(全画面。間隔は設定 `slideshow_interval`) |
| `dupfind.py` / `dupdialog.py` | 同じ画像(SHA-1)・似た画像(dHash 64 ビット)を探す計算 / その画面(別スレッドで探す。ごみ箱へは `MainWindow.trash_files`) |
| `pdfdialog.py` / `pdfexport.py` | PDF 書き出し・印刷の画面 / ページ組み立て |
| `icons.py` | 線画の SVG アイコン(`svg_icon(name)`、`themed(widget, name)` でテーマ色に追従) |
| `theme.py` / `settings_dialog.py` / `appsettings.py` | 外観・設定。設定は QSettings(`IMGVIEWER_INI` でテスト用 INI に切り替え) |
| `shortcut_dialog.py` | ショートカット一覧(F1)。アクションのキー + 固定のキー `FIXED_KEYS`。キーを足したらここにも書く |
| `single_instance.py` | 二重起動防止(QLocalServer。名前はユーザーごと + 環境変数 `IMGVIEWER_INSTANCE`)。`main.py` が送る/待ち受ける → `MainWindow.receive_paths` |
| `shell_integration.py` | 右クリック「Image Viewer で開く」の登録(HKCU\Software\Classes の Directory / Directory\Background / SystemFileAssociations\image)。設定の「Windows 連携」タブ |
| `updater.py` / `update_dialog.py` | 自動更新(k_pdf-viewer から移植)。下の「バージョンと配布」 |

## バージョンと配布(他の PC への更新)

- バージョンは `imgviewer/__init__.py` の `__version__` だけで管理(`主.副.修正`)。機能追加で 副、修正だけなら 修正 を上げ、CHANGELOG.md に書く。
- `package.bat` → `build.bat`(PyInstaller。`tools/make_version_info.py` が exe にバージョンを埋め込む)→ `installer/make_release.ps1`
  → `dist\release\ImageViewer-版-win64.zip` と `.sha256`。
- リリース: `gh release create v版 dist/release/ImageViewer-版-win64.zip dist/release/ImageViewer-版-win64.zip.sha256 -R kentng111/image-viewer --notes "..."`
  (タグ名は `v` + 版。zip の名前は `updater.ASSET_RE` に合わせる)。
- 他の PC: 初回は zip の `install.bat`(`%LOCALAPPDATA%\Programs\ImageViewer`、管理者不要)。以後はアプリの ヘルプ → 更新を確認…
  (`updater.check` → `download`(sha256 照合)→ `prepare` → `launch_swap` = 終了を待って robocopy /MIR で入れ替え・再起動)。
  起動 3 秒後に `_startup_update_check` がこっそり調べ、新しければステータスバーにボタン。設定 `update_repo`(空 = `DEFAULT_REPO`)/ `update_auto`。
- **リポジトリは Public**(GitHub API をログインなしで読むため。2026-12-15 に変更)。push 前に秘密情報・個人情報が入っていないか確認する。
- ソースから実行しているときは自動入れ替えしない(`git pull` で更新)。

## 守ること

- `.bat` は CRLF(`.gitattributes` で固定)、`.ps1` は ASCII のみ。
- ボタンは記号(▾ ◀ ＋ など)ではなく `themed(ボタン, アイコン名, "text"/"muted", 大きさ)` で線のアイコンを付ける(テーマ色に追従)。青い主ボタンにはアイコンを付けない。
- テストでは本物のレジストリ(`Software\Classes`)に書かない(`SettingsDialog.SHELL_ROOT` / `classes_root` にテスト用の場所)。二重起動のテストは `IMGVIEWER_INSTANCE` で名前を分ける。
- テストは本物の保存場所に書かない(`IMGVIEWER_DATA` でグループ・ラベルの保存先を一時フォルダに)。本物のごみ箱にも入れない(`QFile.moveToTrash` を差し替える)。
- 元に戻すは `MainWindow.history`("rename" / "groups")の新しい順。ファイルを動かしてグループも直す処理は `with store.quiet():` で囲む(戻すとファイルとずれるため)。
- テストで画像をダブルクリック相当にすると拡大ビューア(モーダル)で止まる → `open_requested` を外してから。
- 別ウィンドウの画面(比べる・ふるい分け)は、開いたら `activateWindow()`。offscreen のテストでも使用中にしないと、メイン画面のキー(1〜5 など)が先に反応する。
- offscreen ではクリップボードにデータを残したまま終わると落ちる(本物の画面では落ちない)→ テストの最後に `clipboard().clear()`。
- 分かりにくい設定項目には `help_label` / `with_help` でヘルプマークを付け、説明文は `helptexts.py` に書く(短く、＋/− やオン/オフでどうなるかまで)。
  説明はコードの動きと合わせる(書く前に実装を確かめる)。`tests/test_help.py` が使われていない説明を見つける。
- ダイアログのアイコン付きボタンは `setAutoDefault(False)`(フォーカスで青い主ボタンにならないように)。
- テストは画面を出さない(`QT_QPA_PLATFORM=offscreen`)。テスト中は起動時の更新確認をしない(`IMGVIEWER_INI` があれば止める)。
- exe を作り直す前に ImageViewer.exe が起動していないか確認する。
- 動画は `formats.is_video`。画像だけを使う機能(編集・PDF・スライドショー・ふるい分け・比べる)は `formats.images_only` で外す。
  動画再生のため `ImageViewer.spec` で QtMultimedia を外さない(配布物が約 20MB 増える)。

## テスト

```
python tests/test_core.py      # 編集・メタデータ・リネーム
python tests/test_pdf.py       # PDF 書き出し
python tests/test_gui.py       # GUI スモークテスト(offscreen)
python tests/test_updater.py   # 自動更新(ネットワークなし)
python tests/test_ui.py        # アイコン・説明・ショートカット一覧
python tests/test_windows.py   # 右クリック登録(テスト用の場所)・二重起動
python tests/test_labels.py    # 色タグ・評価・絞り込み
python tests/test_stage4.py    # スライドショー・似た画像探し・フォルダの自動更新
python tests/test_v060.py      # 比べる・ふるい分け・撮影日・クリップボード・設定の一括編集・ほかのアプリで開く
python tests/test_v090.py      # ゆがみ補正(計算・編集パネルのタブ・プリセット)
python tests/test_help.py      # ヘルプマーク(全画面の数・説明・ホバー・無効な枠の中)
python tests/test_v070.py      # 外へのドラッグ・地図・色の分布・XMP・検索・動画と GIF(動画は tests/avi_writer.py で作る)
python tests/test_v0120.py     # エクスプローラー風の一覧・置き場所・子グループ・縦並び・フォルダ作成の並べ直し・元に戻す・まとめて地図
```
