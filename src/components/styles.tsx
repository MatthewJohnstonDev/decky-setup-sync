import React from "react";

// Sizes suit the Deck, where Steam lays out its interface at about 854 × 534 CSS pixels.
const CSS = `
.dks { position: absolute; inset: 0; color: #fff; font-size: 14px; line-height: 1.4;
  background: radial-gradient(ellipse at 55% -18%, #263d51 0%, #162636 53%, #101c29 100%); }
.dks h1, .dks h2 { margin: 0; line-height: 1.25; letter-spacing: -.2px; }
.dks h1 { font-size: 24px; overflow: hidden; overflow-wrap: anywhere; display: -webkit-box; -webkit-box-orient: vertical;
  -webkit-line-clamp: 2; }
.dks h2 { font-size: 19px; }
.dks small { display: block; font-size: 13px; color: #b6cfe3; }
.dks svg { flex-shrink: 0; }
.dks-line { display: flex; align-items: center; gap: 7px; }
.dks-dots { display: flex; flex-wrap: wrap; column-gap: 9px; }
.dks-dots > * + *::before { content: "·"; margin-right: 9px; }
.dks .is-ok { color: #74ebbb; }
.dks .is-warn { color: #ffcf7c; }
.dks .is-error { color: #ffadad; }
.dks .is-info { color: #b7e3ff; }
.dks-center { display: flex; align-items: center; justify-content: center; gap: 10px; height: 100%; }
.dks-column { max-width: 1180px; margin: 0 auto; }
.dks-tab { padding: 14px 6px 28px; }
.dks-hero { position: relative; overflow: hidden; box-sizing: border-box; min-height: 126px; padding: 14px 260px 14px 22px;
  display: flex; flex-direction: column; justify-content: center; gap: 5px; border-radius: 5px; border: 1px solid #68bbf833;
  background: radial-gradient(ellipse at 95% 80%, #18648a, transparent 57%), linear-gradient(102deg, #203e55, #1c496a 84%, #125478); }
.dks-hero.is-attention { border-color: #ffcc7638; background: linear-gradient(100deg, #403533, #303342 66%, #1a4762); }
.dks-hero > :not(.dks-art) { position: relative; }
.dks-hero strong { font-size: 14px; }
.dks-hero > .dks-dots { color: #d4e6f4; }
.dks-art { position: absolute; right: 20px; top: 50%; height: 118px; transform: translateY(-50%); }
.dks-tabhead { display: flex; align-items: center; justify-content: space-between; gap: 16px; min-height: 26px; }
.dks-heading { margin: 18px 0 10px; }
.dks-list { display: grid; gap: 7px; }
.dks .dks-entry { width: 100%; min-width: 0; height: auto; min-height: 58px; margin: 0; padding: 8px 14px; box-sizing: border-box;
  display: flex; align-items: center; gap: 13px; text-align: left; border-radius: 4px; color: #fff; background: #ffffff0f;
  font-size: 14px; line-height: 1.35; }
.dks-entry .dks-tile { display: grid; place-items: center; width: 40px; height: 40px; border-radius: 4px; flex-shrink: 0;
  color: #95dfff; background: #68bbf81f; }
.dks-entry .dks-grow { flex: 1; min-width: 0; overflow-wrap: anywhere; }
.dks-entry .dks-grow > div { font-size: 16px; font-weight: 600; }
.dks-entry .dks-end { display: flex; align-items: center; gap: 7px; color: #a3e1ff; font-weight: 600; max-width: 45%; text-align: right;
  overflow-wrap: anywhere; }
.dks-entry[aria-disabled=true] { opacity: .45; }
.dks-notice { display: flex; align-items: center; gap: 12px; margin-bottom: 10px; padding: 10px 14px; border-radius: 4px;
  background: #ffffff12; overflow-wrap: anywhere; }
.dks-notice > span { flex: 1; }
.dks .dks-button { width: auto; min-width: 0; height: 36px; margin: 0; padding: 0 16px; display: inline-flex; align-items: center;
  justify-content: center; gap: 8px; white-space: nowrap; font-size: 14px; line-height: 1; }
.dks .dks-button.is-primary { background: #1675a9; color: #fff; }
.dks-empty { display: flex; align-items: center; gap: 18px; padding: 20px 24px; border: 1px dashed #b1d5f44a; border-radius: 5px;
  color: #c3dbed; }
.dks-actions { display: flex; align-items: center; gap: 10px; }
.dks-undo { margin-bottom: 12px; padding-bottom: 12px; border-bottom: 1px solid #ffffff1c; }

.dks-wizard { position: absolute; inset: 40px 0 48px; padding: 16px 28px 0; box-sizing: border-box; display: flex; flex-direction: column; }
.dks-wizard > .dks-column { width: 100%; }
.dks-wizard > .dks-scroll { flex: 1; min-height: 0; overflow-y: auto; scroll-padding: 40px 0;
  padding: 3px; margin: 0 -3px; width: calc(100% + 6px); max-width: none; box-sizing: border-box; }
.dks-eyebrow { color: #84d1fb; font-size: 12px; font-weight: 600; letter-spacing: .6px; text-transform: uppercase; }
.dks-group { margin: 14px 0 7px; font-weight: 600; color: #b6cfe3; }
.dks-plugin { margin-bottom: 6px; padding: 8px 8px 8px 14px; border-radius: 4px; background: #ffffff0d; }
.dks-row { display: grid; grid-template-columns: minmax(0, 1fr) 132px 132px; gap: 8px; align-items: center; }
.dks-row.is-single { grid-template-columns: minmax(0, 1fr) 272px; }
.dks-row strong { font-size: 15px; }
.dks-row small, .dks-row strong { overflow-wrap: anywhere; }
.dks-tag { margin-left: 7px; padding: 1px 6px; border-radius: 3px; background: #ffffff17; color: #b6cfe3; font-size: 11px; font-weight: 600; }
.dks-none { text-align: center; color: #8ea7ba; font-size: 13px; }
.dks .dks-toggle { width: 100%; min-width: 0; height: 40px; margin: 0; padding: 0 8px; box-sizing: border-box; display: flex; align-items: center;
  justify-content: center; gap: 7px; font-size: 14px; line-height: 1; color: #d4e6f4; background: #ffffff12; }
.dks .dks-toggle[aria-pressed=true] { color: #8cddff; background: #2381b34d; }
.dks .dks-toggle.is-danger[aria-pressed=true] { color: #ffcf7c; background: #a8642e59; }
.dks-choices { display: grid; grid-template-columns: 1fr 1fr; column-gap: 20px; margin-top: 6px; }
.dks-plan { display: flex; align-items: center; gap: 10px; padding: 10px 0; border-top: 1px solid #ffffff1c; }
.dks-plan > span { flex: 1; font-size: 13px; color: #d4e6f4; }
.dks-review { display: flex; justify-content: space-between; gap: 20px; margin-bottom: 5px; padding: 10px 16px; border-radius: 4px;
  background: #ffffff0f; }
.dks-review span { text-align: right; color: #b2defb; }
.dks-info { display: flex; align-items: center; gap: 9px; margin: 0 0 10px; font-size: 13px; color: #c3dbed; }

.dks :is(.dks-entry, .dks-button, .dks-toggle):hover { background: #35546d; color: #fff; }
.dks :is(.dks-entry, .dks-button, .dks-toggle).gpfocus { background: #edf7ff !important; color: #112536 !important;
  box-shadow: 0 0 0 2px #63c9ff, 0 2px 14px #36a9fc44; }
.dks .dks-review.gpfocus { background: #ffffff24; box-shadow: 0 0 0 2px #63c9ff; }
.dks .gpfocus small { color: #3b5871; }
.dks .gpfocus .dks-tile { background: #d4e8f5; color: #13557a; }
.dks .gpfocus .dks-end { color: #115681; }
.dks :is(.dks-button, .dks-toggle):disabled { opacity: .45; }

.dks-modal { width: 540px; max-width: 100%; padding: 6px; box-sizing: border-box; font-size: 14px; line-height: 1.4; color: #fff; }
.dks-modal h2 { margin: 0 0 8px; font-size: 19px; line-height: 1.25; }
.dks-modal p { margin: 0 0 12px; font-size: 13px; color: #b6cfe3; overflow-wrap: anywhere; }
.dks-modal .is-ok { color: #74ebbb; }
.dks-modal .is-warn { color: #ffcf7c; }
.dks-modal .is-error { color: #ffadad; }
.dks-modal label { display: block; margin: 10px 0 5px; font-size: 13px; color: #b6cfe3; }
.dks-modal .dks-pair { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
.dks-modal .dks-field { margin-bottom: 12px; }
.dks-modal .dks-actions { margin-top: 12px; }
.dks-modal .dks-actions > * { flex: 1; min-width: 0; }
.dks-modal .dks-actions > .is-wide { flex: 2; }
.dks-modal .is-primary:not(.gpfocus) { background: #1675a9; color: #fff; }
.dks-modal [aria-pressed=true]:not(.gpfocus) { background: #2381b34d; color: #8cddff; }
.dks-modal .dks-picker { max-height: min(340px, 40vh); overflow-y: auto; margin-bottom: 10px; padding: 8px; border-radius: 4px;
  border: 1px solid #ffffff1a; }
.dks-modal .dks-picker > div { margin-bottom: 4px; padding-bottom: 4px; border-bottom: 1px solid #ffffff0f; }
.dks-modal .dks-nested { padding-left: 26px; }
.dks-modal .dks-code { display: flex; align-items: center; gap: 16px; padding: 12px; border-radius: 4px; background: #ffffff0a; }
.dks-modal .dks-code > svg { flex-shrink: 0; padding: 10px; border-radius: 4px; background: #fff; }
.dks-modal .dks-code strong { display: block; margin: 6px 0; font-size: 22px; letter-spacing: 3px; color: #8cddff; }
@media (min-width: 1100px) {
  .dks-tab { padding-left: 24px; padding-right: 24px; }
  .dks-hero { min-height: 150px; padding-left: 30px; padding-right: 300px; }
  .dks-art { height: 140px; right: 34px; }
}
`;

export const Styles: React.FC = () => <style>{CSS}</style>;
