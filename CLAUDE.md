# 開発の引き継ぎ

日本語で対応する。最初に PROGRESS.md と TODO.md を読み、設計判断は DESIGN.md（特に3章と11章）に従う。

## 守ること
- 重要な仕様は選択肢、長所と短所、おすすめを示してユーザーに確認する。スキー技術の判断も相談する。
- 検証結果を捏造しない。件数を添え、平均点モデルと必ず比べる。
- 検証は検定会単位で分割する。得点テロップと音声をモデルに入力しない。
- 不明な値はNULL/NaN。推定で埋めない。画面上の角度を実際の3次元角度と書かない。
- YouTubeの自動ダウンロード機能を作らない。`rights` が空の動画と、`kind` が「受験者」でない滑走を学習に使わない。
- 動画、得点、個人名、教程の本文をコミットしない。
- 有料サービスや外部送信は事前に確認する。

## 構成
`skiai/`: media(FFmpeg) → detect → track → pose → metrics。pipelineが1本を処理し、jobsが順番に実行、serverがAPI、webが画面。ocrは画面の得点表示を読み、入力の候補だけを返す。動画（videos）の中に滑走（runs）が複数あり、骨格は `data/videos/<id>/runs/` に滑走ごとに保存する。
`scripts/`: check_env（環境確認）、eval_*（Ski2DPoseでの精度測定）。

## コマンド
- テスト: `python -m pytest -q`
- 起動: `python -m skiai`（保存先は `SKIAI_DATA`、`SKIAI_MODELS` で変更可）
- 精度測定用データ: https://www.epfl.ch/labs/cvlab/data/ski-2dpose-dataset （ライセンス記載なし。個人・研究利用のみ）
