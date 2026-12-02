# DESIGN.md — Top Pick スライド（ElevenLabs調 editorial）

出典: ユーザー提供のデザイン仕様（要約版）。Top Pick HTML（16:9スライド）の見た目の参考。
構成・文章・機械チェックは consulting-pptx-skill の規約を優先する（衝突時はスキル側）。

## Overview
- 印刷雑誌のような静かな editorial。オフホワイトの地に、暖色寄りのほぼ黒のインク。
- ブランドの色味は「写真的」: ミント・ピーチ・ラベンダー・スカイ・ローズの淡い放射グラデーションの球（orb）が雰囲気としてのみ登場。
- ネオン・飽和色のCTA・暗色ダッシュボード調は使わない。
- 見出しは細い serif（Waldenburg Light 相当・weight 300）、本文は Inter。

## Colors
| トークン | 値 | 用途 |
|---|---|---|
| primary | #292524 | 主要アクション（ほぼ黒のピル） |
| primary-active | #0c0a09 | 押下 |
| canvas | #f5f5f5 | 背景 |
| canvas-soft | #fafafa | 交互の帯 |
| surface-card | #ffffff | カード |
| surface-strong | #f0efed | バッジ・アイコン板 |
| surface-dark | #0c0a09 | ダークの帯（稀） |
| surface-dark-elevated | #1c1917 | ダーク上のカード |
| hairline | #e7e5e4 | 1px 罫線 |
| hairline-soft | #f0efed | 薄い罫線 |
| hairline-strong | #d6d3d1 | 強い枠 |
| ink | #0c0a09 | 見出し・主テキスト |
| body | #4e4e4e | 本文 |
| muted | #777169 | 補助 |
| muted-soft | #a8a29e | 無効 |
| gradient-mint | #a7e5d3 | orb |
| gradient-peach | #f4c5a8 | orb |
| gradient-lavender | #c8b8e0 | orb |
| gradient-sky | #a8c8e8 | orb |
| gradient-rose | #e8b8c4 | orb |
| success | #16a34a / error | #dc2626 |

orb は背景の雰囲気（radial-gradient）としてのみ使用。ボタン塗り・文字色・カード面には使わない。

## Typography
- Display: Waldenburg Light（代替: EB Garamond 300）、weight 300 固定。太字にしない。
- Body: Inter 400/500、letter-spacing +0.15〜0.18px。
- 見出し階層: display-mega 64px/1.05/-1.92px、display-xl 48px、display-lg 36px/1.17/-0.36px、display-md 32px、display-sm 24px。
- title-md 20px/500、title-sm 18px/500、body-md 16px/400/1.5、body-sm 15px、caption 14px、caption-uppercase 12px/600/+0.96px（ラベル・バッジ）。
- 本文は 400/500 を保つ（300 にしない）。

## Layout / Shape
- 基本単位 4px。spacing: 4/8/12/16/20/24/32/48、セクション 96px。
- 最大コンテンツ幅 約1200px、余白は編集誌のように広く。
- radius: カード xl=16px、orbカード xxl=24px、ボタン・バッジ pill=9999px、入力 8px。
- elevation: 1px hairline + 極薄い影 `0 4px 16px rgba(0,0,0,0.04)`（1段のみ）。

## Components（スライドで使うもの）
- badge-pill: surface-strong 地、ink 文字、caption-uppercase、padding 4×10。
- feature-card: 白、ink、radius 16、padding 24、1px hairline。
- gradient-orb-card: canvas-soft 地、radius 24、padding 32、背後に orb 1色。
- button-primary: #292524 のピル、白文字、15px/500。

## Do / Don't
- Do: 見出しは weight 300 の serif。CTAはインクのピルだけ。orb は装飾のみ。
- Don't: 飽和色のCTA、見出しの太字、orbをボタン/文字色/面に使う、CTAの角を直角にする。
