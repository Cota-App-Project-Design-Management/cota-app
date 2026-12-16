"""
Cronograma Gantt interactivo estilo Google Calendar para COTA APP (05. PARTIDAS Y TAREAS).

Permite:
- Arrastrar barras de tareas horizontalmente para mover sus fechas de Inicio y Fin
  preservando su duración.
- Estirar o acortar los bordes izquierdo y derecho de cada barra para ajustar la
  duración día a día.
- Arrastrar la barra resumen de una Partida para desplazar en bloque todas sus tareas.
- Sincronización inmediata con `st.session_state.tasks`, los editores de tareas debajo
  y la detección de cruces de contratistas.
"""

from __future__ import annotations

import datetime
import hashlib
import html as html_lib
import json
import re
import sys
from typing import Any

import pandas as pd
import streamlit as st

from cota.cotizacion import extraer_descripcion_tarea, limpiar_nombre_partida
from cota.db import clear_base_dfs
from cota.utils import parse_date, safe_str

PALETA_PARTIDAS_GANTT = [
    "#C85A32",
    "#2B6CB0",
    "#4A7C59",
    "#D98A2B",
    "#7B4B94",
    "#1D7874",
    "#9C4221",
    "#4C51BF",
]

_GANTT_COMPONENT_NAME = "cota_interactive_gantt_v1"

_GANTT_HTML = r"""<div id="cota-gantt-root"></div>"""

_GANTT_CSS = r"""
:host {
  display: block;
  width: 100%;
  font-family: 'Manrope', 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
  color: #262320;
  box-sizing: border-box;
}

*, *::before, *::after {
  box-sizing: border-box;
}

.g-shell {
  background: #FFFFFF;
  border: 1px solid #DFD9CE;
  border-radius: 12px;
  overflow: hidden;
  box-shadow: 0 2px 10px rgba(38, 35, 32, 0.05);
  position: relative;
}

.g-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px 12px;
  padding: 9px 14px;
  background: #FAF8F5;
  border-bottom: 1px solid #E6E0D6;
}

.g-hint {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  font-size: 11.5px;
  color: #5C554D;
  font-weight: 500;
}

.g-hint-pill {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  background: #EFECE6;
  color: #3A352F;
  padding: 3px 8px;
  border-radius: 6px;
  font-weight: 600;
  font-size: 11px;
}

.g-saving-badge {
  display: none;
  align-items: center;
  gap: 5px;
  background: #FFF2EC;
  color: #C85A32;
  border: 1px solid #F0C4B3;
  padding: 3px 9px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 700;
}

.g-saving-badge.is-visible {
  display: inline-flex;
}

.g-controls {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.g-btn-group {
  display: inline-flex;
  align-items: center;
  background: #EFECE6;
  border: 1px solid #DFD9CE;
  border-radius: 8px;
  padding: 2px;
  gap: 2px;
}

.g-btn {
  appearance: none;
  border: 1px solid transparent;
  background: transparent;
  color: #4A453E;
  font-family: inherit;
  font-size: 11.5px;
  font-weight: 600;
  padding: 4px 9px;
  border-radius: 6px;
  cursor: pointer;
  transition: background 0.14s ease, color 0.14s ease, box-shadow 0.14s ease;
  white-space: nowrap;
}

.g-btn:hover {
  background: #FFFFFF;
  color: #262320;
}

.g-btn.is-active {
  background: #FFFFFF;
  color: #C85A32;
  border-color: #E6D4CC;
  box-shadow: 0 1px 3px rgba(38, 35, 32, 0.08);
}

.g-btn-ghost {
  background: #FFFFFF;
  border: 1px solid #DFD9CE;
  color: #3A352F;
}

.g-btn-ghost:hover {
  border-color: #C85A32;
  color: #C85A32;
  background: #FFF9F6;
}

.g-scroller {
  position: relative;
  overflow-x: auto;
  overflow-y: auto;
  max-height: 640px;
  background: #FFFFFF;
  scrollbar-width: thin;
  scrollbar-color: #CFC7BA #F5F2EC;
}

.g-scroller::-webkit-scrollbar {
  height: 9px;
  width: 9px;
}

.g-scroller::-webkit-scrollbar-track {
  background: #F5F2EC;
}

.g-scroller::-webkit-scrollbar-thumb {
  background: #CFC7BA;
  border-radius: 999px;
  border: 2px solid #F5F2EC;
}

.g-scroller::-webkit-scrollbar-thumb:hover {
  background: #B5AA99;
}

.g-canvas {
  position: relative;
  min-width: 100%;
}

/* Header */
.g-header {
  display: flex;
  position: sticky;
  top: 0;
  z-index: 30;
  background: #FAF8F5;
  border-bottom: 1.5px solid #DFD9CE;
}

.g-corner {
  position: sticky;
  left: 0;
  z-index: 35;
  flex: 0 0 276px;
  width: 276px;
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  padding: 8px 12px;
  background: #FAF8F5;
  border-right: 1.5px solid #DFD9CE;
  font-size: 10.5px;
  font-weight: 800;
  letter-spacing: 0.45px;
  text-transform: uppercase;
  color: #5C554D;
  box-shadow: 2px 0 6px rgba(38, 35, 32, 0.04);
}

.g-timeline-head {
  position: relative;
  flex: 0 0 auto;
}

.g-months-row {
  display: flex;
  height: 22px;
  border-bottom: 1px solid #EAE5DC;
}

.g-month-cell {
  display: flex;
  align-items: center;
  padding-left: 8px;
  font-size: 10px;
  font-weight: 800;
  letter-spacing: 0.6px;
  text-transform: uppercase;
  color: #6E665E;
  border-right: 1px solid #DFD9CE;
  overflow: hidden;
  white-space: nowrap;
}

.g-days-row {
  display: flex;
  height: 30px;
}

.g-day-cell {
  flex: 0 0 auto;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  line-height: 1.05;
  border-right: 1px solid #EFECE6;
  font-variant-numeric: tabular-nums;
  user-select: none;
  transition: background 0.1s ease;
}

.g-day-cell.is-weekend {
  background: #F3EFE8;
}

.g-day-cell.is-monday {
  border-left: 1px solid #D8CFC2;
}

.g-day-cell.is-today {
  background: #FCEAE2;
  color: #C85A32;
}

.g-day-cell.is-drag-target {
  background: #C85A32 !important;
  color: #FFFFFF !important;
}

.g-day-dow {
  font-size: 9px;
  font-weight: 600;
  opacity: 0.78;
}

.g-day-num {
  font-size: 11px;
  font-weight: 800;
}

/* Body & Rows */
.g-body {
  position: relative;
}

.g-row {
  display: flex;
  align-items: stretch;
  min-height: 34px;
  border-bottom: 1px solid #F1ECE3;
  position: relative;
}

.g-row.is-partida {
  min-height: 36px;
  background: #FAF7F2;
  border-bottom: 1px solid #E7E0D5;
}

.g-row.is-partida.has-sep {
  border-top: 1.5px dashed #C8BFA8;
}

.g-row.is-task:hover {
  background: #FDFBF8;
}

.g-row.is-hidden {
  display: none;
}

.g-label-cell {
  position: sticky;
  left: 0;
  z-index: 20;
  flex: 0 0 276px;
  width: 276px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  padding: 4px 10px;
  background: #FFFFFF;
  border-right: 1.5px solid #DFD9CE;
  box-shadow: 2px 0 6px rgba(38, 35, 32, 0.04);
  overflow: hidden;
}

.g-row.is-partida .g-label-cell {
  background: #FAF7F2;
  cursor: pointer;
}

.g-row.is-partida .g-label-cell:hover {
  background: #F4EFE6;
}

.g-row.is-task:hover .g-label-cell {
  background: #FDFBF8;
}

.g-label-main {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  flex: 1 1 auto;
}

.g-caret {
  font-size: 10px;
  color: #6E665E;
  width: 12px;
  text-align: center;
  flex: 0 0 auto;
}

.g-dot {
  width: 9px;
  height: 9px;
  border-radius: 2px;
  flex: 0 0 auto;
}

.g-label-text {
  font-size: 11.5px;
  color: #262320;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.g-row.is-partida .g-label-text {
  font-weight: 800;
  letter-spacing: 0.2px;
}

.g-row.is-task .g-label-main {
  padding-left: 12px;
}

.g-row.is-task .g-label-text {
  font-weight: 600;
  color: #36312C;
}

.g-dur-chip {
  flex: 0 0 auto;
  font-size: 10px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  color: #6E665E;
  background: #F2EEE7;
  padding: 2px 6px;
  border-radius: 999px;
}

.g-row.is-partida .g-dur-chip {
  background: #EAE4DA;
  color: #3A352F;
}

/* Track */
.g-track {
  position: relative;
  flex: 0 0 auto;
  overflow: visible;
}

.g-grid-bg {
  position: absolute;
  inset: 0;
  pointer-events: none;
  display: flex;
}

.g-grid-col {
  flex: 0 0 auto;
  height: 100%;
  border-right: 1px solid #F3EFE8;
}

.g-grid-col.is-weekend {
  background: rgba(235, 229, 218, 0.38);
}

.g-grid-col.is-monday {
  border-left: 1px solid #E3DCD0;
}

.g-grid-col.is-today {
  background: rgba(200, 90, 50, 0.07);
}

/* Today vertical marker */
.g-today-line {
  position: absolute;
  top: 0;
  bottom: 0;
  width: 2px;
  background: #C85A32;
  opacity: 0.72;
  pointer-events: none;
  z-index: 12;
}

.g-today-tag {
  position: absolute;
  top: 2px;
  transform: translateX(-50%);
  background: #C85A32;
  color: #FFFFFF;
  font-size: 8.5px;
  font-weight: 800;
  letter-spacing: 0.4px;
  padding: 1px 4px;
  border-radius: 4px;
  white-space: nowrap;
}

/* Active drag guide band */
.g-drag-band {
  position: absolute;
  top: 0;
  bottom: 0;
  background: rgba(200, 90, 50, 0.09);
  border-left: 1.5px dashed #C85A32;
  border-right: 1.5px dashed #C85A32;
  pointer-events: none;
  z-index: 10;
  display: none;
}

/* Bars */
.g-bar {
  position: absolute;
  top: 50%;
  transform: translateY(-50%);
  border-radius: 6px;
  user-select: none;
  touch-action: none;
  display: flex;
  align-items: center;
  z-index: 14;
  transition: box-shadow 0.14s ease, filter 0.14s ease;
}

.g-bar-partida {
  height: 20px;
  cursor: grab;
  box-shadow: 0 1px 3px rgba(38, 35, 32, 0.14);
}

.g-bar-partida:hover {
  filter: brightness(1.04);
  box-shadow: 0 2px 7px rgba(38, 35, 32, 0.2);
}

.g-bar-task {
  height: 22px;
  cursor: grab;
  border-style: solid;
  border-width: 1.5px;
}

.g-bar-task:hover {
  box-shadow: 0 2px 8px rgba(38, 35, 32, 0.15);
  z-index: 18;
}

.g-bar.is-dragging {
  cursor: grabbing !important;
  z-index: 26 !important;
  box-shadow: 0 6px 18px rgba(38, 35, 32, 0.24), 0 0 0 2px #FFFFFF, 0 0 0 3.5px #C85A32 !important;
  transition: none !important;
}

.g-bar-task.is-resizing {
  cursor: ew-resize !important;
}

.g-bar-stripe {
  position: absolute;
  left: 0;
  top: 0;
  bottom: 0;
  width: 4px;
  border-radius: 4px 0 0 4px;
  pointer-events: none;
}

/* Resize handles */
.g-handle {
  position: absolute;
  top: -2px;
  bottom: -2px;
  width: 9px;
  cursor: ew-resize;
  z-index: 6;
  display: flex;
  align-items: center;
  justify-content: center;
}

.g-handle-left {
  left: -2px;
  border-radius: 6px 0 0 6px;
}

.g-handle-right {
  right: -2px;
  border-radius: 0 6px 6px 0;
}

.g-handle::after {
  content: '';
  width: 3px;
  height: 11px;
  border-radius: 2px;
  background: currentColor;
  opacity: 0;
  transition: opacity 0.12s ease, transform 0.12s ease;
}

.g-bar-task:hover .g-handle::after,
.g-bar-task.is-dragging .g-handle::after {
  opacity: 0.88;
}

.g-handle:hover::after {
  opacity: 1 !important;
  transform: scaleY(1.18);
}

.g-bar-text {
  position: absolute;
  top: 50%;
  transform: translateY(-50%);
  font-size: 10.5px;
  font-weight: 700;
  color: #262320;
  white-space: nowrap;
  pointer-events: none;
  z-index: 13;
  font-variant-numeric: tabular-nums;
  padding: 1px 5px;
  border-radius: 4px;
  background: rgba(255, 255, 255, 0.78);
}

.g-row.is-partida .g-bar-text {
  background: rgba(250, 247, 242, 0.85);
}

/* Floating Live Drag HUD */
.g-hud {
  position: fixed;
  z-index: 9999;
  display: none;
  align-items: center;
  gap: 8px;
  background: #262320;
  color: #FAF8F5;
  padding: 6px 11px;
  border-radius: 8px;
  font-size: 11.5px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  box-shadow: 0 8px 22px rgba(24, 20, 17, 0.28);
  pointer-events: none;
  white-space: nowrap;
}

.g-hud.is-visible {
  display: inline-flex;
}

.g-hud-delta {
  background: #C85A32;
  color: #FFFFFF;
  padding: 1px 6px;
  border-radius: 999px;
  font-size: 10.5px;
}

.g-hud-esc {
  color: #BFB7AC;
  font-size: 10px;
  font-weight: 500;
}

/* Hover Tooltip */
.g-tooltip {
  position: fixed;
  z-index: 9998;
  display: none;
  min-width: 225px;
  max-width: 310px;
  background: #FFFFFF;
  border: 1px solid #DFD9CE;
  border-radius: 10px;
  padding: 10px 12px;
  box-shadow: 0 10px 26px rgba(38, 35, 32, 0.16);
  pointer-events: none;
  font-size: 11.5px;
  color: #262320;
}

.g-tooltip.is-visible {
  display: block;
}

.g-tt-head {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 10.5px;
  font-weight: 800;
  text-transform: uppercase;
  letter-spacing: 0.35px;
  color: #6E665E;
  margin-bottom: 3px;
}

.g-tt-title {
  font-size: 12.5px;
  font-weight: 800;
  color: #262320;
  margin-bottom: 7px;
  line-height: 1.25;
}

.g-tt-grid {
  display: grid;
  grid-template-columns: auto 1fr;
  gap: 3px 10px;
  font-variant-numeric: tabular-nums;
}

.g-tt-k {
  color: #7A7268;
  font-weight: 600;
}

.g-tt-v {
  color: #262320;
  font-weight: 700;
  text-align: right;
}

.g-tt-foot {
  margin-top: 8px;
  padding-top: 6px;
  border-top: 1px solid #EFECE6;
  font-size: 10px;
  color: #8A7F73;
  font-weight: 600;
}

.g-empty {
  padding: 24px;
  text-align: center;
  color: #6E665E;
  font-size: 12.5px;
}
"""

_GANTT_JS = r"""
export default function(component) {
  const { data, setTriggerValue, parentElement } = component;
  const root = parentElement.querySelector('#cota-gantt-root') || parentElement;
  root.innerHTML = '';

  if (!data || !Array.isArray(data.rows) || data.rows.length === 0) {
    const empty = document.createElement('div');
    empty.className = 'g-empty';
    empty.textContent = 'No hay tareas con fechas asignadas para mostrar en el Gantt.';
    root.appendChild(empty);
    return () => {};
  }

  const MS_DAY = 86400000;
  const DOW_ES = ['Dom', 'Lun', 'Mar', 'Mié', 'Jue', 'Vie', 'Sáb'];
  const MON_ES = ['ENE', 'FEB', 'MAR', 'ABR', 'MAY', 'JUN', 'JUL', 'AGO', 'SEP', 'OCT', 'NOV', 'DIC'];
  const ZOOM_PX = { compact: 26, normal: 40, wide: 56 };

  function parseIsoUTC(iso) {
    const parts = String(iso || '').split('-');
    if (parts.length !== 3) return Date.UTC(2026, 0, 1);
    return Date.UTC(parseInt(parts[0], 10), parseInt(parts[1], 10) - 1, parseInt(parts[2], 10));
  }

  function utcToIso(ms) {
    const d = new Date(ms);
    const y = d.getUTCFullYear();
    const m = String(d.getUTCMonth() + 1).padStart(2, '0');
    const day = String(d.getUTCDate()).padStart(2, '0');
    return `${y}-${m}-${day}`;
  }

  function utcToDM(ms) {
    const d = new Date(ms);
    return `${String(d.getUTCDate()).padStart(2, '0')}/${String(d.getUTCMonth() + 1).padStart(2, '0')}`;
  }

  function utcToDMY(ms) {
    const d = new Date(ms);
    return `${String(d.getUTCDate()).padStart(2, '0')}/${String(d.getUTCMonth() + 1).padStart(2, '0')}/${d.getUTCFullYear()}`;
  }

  function hexToRgba(hex, alpha) {
    const clean = String(hex || '#C85A32').replace('#', '');
    if (clean.length !== 6) return `rgba(200,90,50,${alpha})`;
    const r = parseInt(clean.slice(0, 2), 16);
    const g = parseInt(clean.slice(2, 4), 16);
    const b = parseInt(clean.slice(4, 6), 16);
    return `rgba(${r},${g},${b},${alpha})`;
  }

  // Persisted UI state across Streamlit reruns (zoom, scroll anchor, collapsed partidas)
  const store = (window.__cotaGanttUI = window.__cotaGanttUI || {});
  const stateKey = data.project_key || 'default';
  if (!store[stateKey]) {
    store[stateKey] = {
      zoom: 'normal',
      extraBefore: 0,
      extraAfter: 0,
      scrollAnchorMs: null,
      scrollSubPx: 0,
      collapsed: {},
    };
  }
  const uiState = store[stateKey];

  // Clone rows locally so drag updates work smoothly and optimistically
  const rows = data.rows.map((r) => ({
    ...r,
    startMs: parseIsoUTC(r.inicio_iso),
    endMs: parseIsoUTC(r.fin_iso),
  }));

  const baseMinMs = parseIsoUTC(data.min_date);
  const baseMaxMs = parseIsoUTC(data.max_date);
  const todayMs = parseIsoUTC(data.today);

  let activeCleanupFns = [];
  let dragCleanup = null;

  function registerCleanup(fn) {
    activeCleanupFns.push(fn);
  }

  function getRangeBounds() {
    let minMs = baseMinMs - uiState.extraBefore * MS_DAY;
    let maxMs = baseMaxMs + uiState.extraAfter * MS_DAY;
    for (const r of rows) {
      if (r.startMs - 2 * MS_DAY < minMs) minMs = r.startMs - 2 * MS_DAY;
      if (r.endMs + 4 * MS_DAY > maxMs) maxMs = r.endMs + 4 * MS_DAY;
    }
    const totalDays = Math.max(21, Math.round((maxMs - minMs) / MS_DAY) + 1);
    return { minMs, totalDays };
  }

  // Build shell + floating HUD + floating tooltip
  const shell = document.createElement('div');
  shell.className = 'g-shell';

  const toolbar = document.createElement('div');
  toolbar.className = 'g-toolbar';

  const hintBox = document.createElement('div');
  hintBox.className = 'g-hint';

  const p1 = document.createElement('span');
  p1.className = 'g-hint-pill';
  p1.textContent = '✋ Arrastra barra: mover fechas';
  const p2 = document.createElement('span');
  p2.className = 'g-hint-pill';
  p2.textContent = '↔ Arrastra bordes: cambiar duración';
  const savingBadge = document.createElement('span');
  savingBadge.className = 'g-saving-badge';
  savingBadge.textContent = '⏳ Guardando fechas...';
  hintBox.append(p1, p2, savingBadge);

  const controls = document.createElement('div');
  controls.className = 'g-controls';

  const btnPrev = document.createElement('button');
  btnPrev.type = 'button';
  btnPrev.className = 'g-btn g-btn-ghost';
  btnPrev.textContent = '◀ -7d';
  btnPrev.title = 'Agregar 7 días antes del inicio visible';

  const btnToday = document.createElement('button');
  btnToday.type = 'button';
  btnToday.className = 'g-btn g-btn-ghost';
  btnToday.textContent = '📅 Hoy';
  btnToday.title = 'Desplazar a la fecha de hoy';

  const btnNext = document.createElement('button');
  btnNext.type = 'button';
  btnNext.className = 'g-btn g-btn-ghost';
  btnNext.textContent = '+7d ▶';
  btnNext.title = 'Agregar 7 días después del final visible';

  const zoomGroup = document.createElement('div');
  zoomGroup.className = 'g-btn-group';
  const zoomButtons = {};
  for (const [zKey, zLbl] of [['compact', 'Compacto'], ['normal', 'Normal'], ['wide', 'Amplio']]) {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'g-btn' + (uiState.zoom === zKey ? ' is-active' : '');
    b.textContent = zLbl;
    b.addEventListener('click', () => {
      uiState.zoom = zKey;
      for (const k of Object.keys(zoomButtons)) {
        zoomButtons[k].classList.toggle('is-active', k === zKey);
      }
      renderGrid(true);
    });
    zoomButtons[zKey] = b;
    zoomGroup.appendChild(b);
  }

  controls.append(btnPrev, btnToday, btnNext, zoomGroup);
  toolbar.append(hintBox, controls);

  const scroller = document.createElement('div');
  scroller.className = 'g-scroller';

  const hud = document.createElement('div');
  hud.className = 'g-hud';

  const tooltip = document.createElement('div');
  tooltip.className = 'g-tooltip';

  shell.append(toolbar, scroller, hud, tooltip);
  root.appendChild(shell);

  let currentMinMs = baseMinMs;
  let currentTotalDays = 21;
  let currentDayW = ZOOM_PX[uiState.zoom] || 40;
  let isDragging = false;

  // Save scroll position anchored to calendar date
  const onScroll = () => {
    const dayFloat = scroller.scrollLeft / currentDayW;
    const wholeDays = Math.floor(dayFloat);
    uiState.scrollAnchorMs = currentMinMs + wholeDays * MS_DAY;
    uiState.scrollSubPx = (dayFloat - wholeDays) * currentDayW;
  };
  scroller.addEventListener('scroll', onScroll, { passive: true });
  registerCleanup(() => scroller.removeEventListener('scroll', onScroll));

  btnPrev.addEventListener('click', () => {
    uiState.extraBefore += 7;
    renderGrid(true);
    scroller.scrollLeft = Math.max(0, scroller.scrollLeft - 5 * currentDayW);
  });

  btnNext.addEventListener('click', () => {
    uiState.extraAfter += 7;
    renderGrid(true);
    scroller.scrollLeft = scroller.scrollLeft + 5 * currentDayW;
  });

  btnToday.addEventListener('click', () => {
    const { minMs, totalDays } = getRangeBounds();
    const maxMs = minMs + (totalDays - 1) * MS_DAY;
    if (todayMs < minMs) {
      uiState.extraBefore += Math.ceil((minMs - todayMs) / MS_DAY) + 4;
      renderGrid(false);
    } else if (todayMs > maxMs) {
      uiState.extraAfter += Math.ceil((todayMs - maxMs) / MS_DAY) + 7;
      renderGrid(false);
    }
    const idxToday = Math.round((todayMs - currentMinMs) / MS_DAY);
    const targetX = Math.max(0, idxToday * currentDayW - (scroller.clientWidth - 276) * 0.35);
    scroller.scrollTo({ left: targetX, behavior: 'smooth' });
  });

  function showTooltip(e, row) {
    if (isDragging) return;
    tooltip.innerHTML = '';

    const head = document.createElement('div');
    head.className = 'g-tt-head';
    const dot = document.createElement('span');
    dot.className = 'g-dot';
    dot.style.background = row.color;
    const partSpan = document.createElement('span');
    partSpan.textContent = row.partida;
    head.append(dot, partSpan);

    const title = document.createElement('div');
    title.className = 'g-tt-title';
    title.textContent = row.row_type === 'partida' ? `Resumen · ${row.partida}` : row.tarea_full;

    const grid = document.createElement('div');
    grid.className = 'g-tt-grid';

    const dur = Math.max(1, Math.round((row.endMs - row.startMs) / MS_DAY) + 1);
    const pairs = row.row_type === 'partida'
      ? [
          ['Tipo', 'Resumen de Partida'],
          ['Tareas', String(row.task_count || 0)],
          ['Inicio', utcToDMY(row.startMs)],
          ['Fin', utcToDMY(row.endMs)],
          ['Duración', `${dur} día${dur === 1 ? '' : 's'}`],
        ]
      : [
          ['Estado', row.estado],
          ['Contratista', row.contratista],
          ['Inicio', utcToDMY(row.startMs)],
          ['Fin', utcToDMY(row.endMs)],
          ['Duración', `${dur} día${dur === 1 ? '' : 's'}`],
        ];

    for (const [k, v] of pairs) {
      const dk = document.createElement('div');
      dk.className = 'g-tt-k';
      dk.textContent = k;
      const dv = document.createElement('div');
      dv.className = 'g-tt-v';
      dv.textContent = v;
      grid.append(dk, dv);
    }

    const foot = document.createElement('div');
    foot.className = 'g-tt-foot';
    foot.textContent = row.row_type === 'partida'
      ? '✋ Arrastra esta barra para mover toda la partida'
      : '✋ Arrastra para mover · ↔ Arrastra bordes para alargar/acortar';

    tooltip.append(head, title, grid, foot);
    tooltip.classList.add('is-visible');
    positionTooltip(e.clientX, e.clientY);
  }

  function positionTooltip(cx, cy) {
    const pad = 14;
    const w = tooltip.offsetWidth || 250;
    const h = tooltip.offsetHeight || 150;
    let left = cx + pad;
    let top = cy + pad;
    if (left + w > window.innerWidth - 10) left = Math.max(10, cx - w - pad);
    if (top + h > window.innerHeight - 10) top = Math.max(10, cy - h - pad);
    tooltip.style.left = `${left}px`;
    tooltip.style.top = `${top}px`;
  }

  function hideTooltip() {
    tooltip.classList.remove('is-visible');
  }

  function formatBarLabel(row) {
    const dur = Math.max(1, Math.round((row.endMs - row.startMs) / MS_DAY) + 1);
    const sTxt = utcToDM(row.startMs);
    const eTxt = utcToDM(row.endMs);
    if (row.row_type === 'partida') {
      return `● ${sTxt} → ${eTxt} (${dur}d total)`;
    }
    return `${row.estado} · ${sTxt}→${eTxt} (${dur}d)`;
  }

  function renderGrid(preserveScroll) {
    const { minMs, totalDays } = getRangeBounds();
    const dayW = ZOOM_PX[uiState.zoom] || 40;
    currentMinMs = minMs;
    currentTotalDays = totalDays;
    currentDayW = dayW;

    const trackW = totalDays * dayW;
    scroller.innerHTML = '';

    const canvas = document.createElement('div');
    canvas.className = 'g-canvas';
    canvas.style.width = `${276 + trackW}px`;

    // ---- Sticky Header ----
    const header = document.createElement('div');
    header.className = 'g-header';

    const corner = document.createElement('div');
    corner.className = 'g-corner';
    const cornerLeft = document.createElement('span');
    cornerLeft.textContent = 'Partida / Tarea';
    const cornerRight = document.createElement('span');
    cornerRight.textContent = 'Dur.';
    corner.append(cornerLeft, cornerRight);

    const tlHead = document.createElement('div');
    tlHead.className = 'g-timeline-head';
    tlHead.style.width = `${trackW}px`;

    const monthsRow = document.createElement('div');
    monthsRow.className = 'g-months-row';
    const daysRow = document.createElement('div');
    daysRow.className = 'g-days-row';

    const dayHeaderCells = [];
    const monthBuckets = [];

    for (let i = 0; i < totalDays; i++) {
      const ms = minMs + i * MS_DAY;
      const d = new Date(ms);
      const y = d.getUTCFullYear();
      const m = d.getUTCMonth();
      const dom = d.getUTCDate();
      const dow = d.getUTCDay();
      const mKey = `${y}-${m}`;

      if (monthBuckets.length === 0 || monthBuckets[monthBuckets.length - 1].key !== mKey) {
        monthBuckets.push({ key: mKey, label: `${MON_ES[m]} ${y}`, count: 1 });
      } else {
        monthBuckets[monthBuckets.length - 1].count += 1;
      }

      const cell = document.createElement('div');
      cell.className = 'g-day-cell';
      if (dow === 0 || dow === 6) cell.classList.add('is-weekend');
      if (dow === 1 && i > 0) cell.classList.add('is-monday');
      if (ms === todayMs) cell.classList.add('is-today');
      cell.style.width = `${dayW}px`;

      const dowEl = document.createElement('span');
      dowEl.className = 'g-day-dow';
      dowEl.textContent = dayW <= 28 ? DOW_ES[dow].slice(0, 1) : DOW_ES[dow];
      const numEl = document.createElement('span');
      numEl.className = 'g-day-num';
      numEl.textContent = String(dom);
      cell.append(dowEl, numEl);
      daysRow.appendChild(cell);
      dayHeaderCells.push(cell);
    }

    for (const mb of monthBuckets) {
      const mc = document.createElement('div');
      mc.className = 'g-month-cell';
      mc.style.width = `${mb.count * dayW}px`;
      mc.textContent = mb.label;
      monthsRow.appendChild(mc);
    }

    tlHead.append(monthsRow, daysRow);
    header.append(corner, tlHead);

    // ---- Body ----
    const body = document.createElement('div');
    body.className = 'g-body';

    // Full-height active drag highlight band (positioned relative to body, offset by 276px)
    const dragBand = document.createElement('div');
    dragBand.className = 'g-drag-band';
    body.appendChild(dragBand);

    // Full-height Today vertical line
    const todayIdx = Math.round((todayMs - minMs) / MS_DAY);
    if (todayIdx >= 0 && todayIdx < totalDays) {
      const tLine = document.createElement('div');
      tLine.className = 'g-today-line';
      tLine.style.left = `${276 + todayIdx * dayW + Math.floor(dayW / 2)}px`;
      const tTag = document.createElement('span');
      tTag.className = 'g-today-tag';
      tTag.textContent = 'HOY';
      tLine.appendChild(tTag);
      body.appendChild(tLine);
    }

    // Track row DOM references for live updates during drag
    const rowRefs = new Map();

    function applyRowVisual(row) {
      const ref = rowRefs.get(row);
      if (!ref) return;
      const startIdx = Math.round((row.startMs - minMs) / MS_DAY);
      const endIdx = Math.round((row.endMs - minMs) / MS_DAY);
      const dur = Math.max(1, endIdx - startIdx + 1);
      const leftPx = startIdx * dayW + 2;
      const widthPx = Math.max(dayW - 4, dur * dayW - 4);
      ref.bar.style.left = `${leftPx}px`;
      ref.bar.style.width = `${widthPx}px`;
      ref.barText.style.left = `${leftPx + widthPx + 7}px`;
      ref.barText.textContent = formatBarLabel(row);
      ref.durChip.textContent = `${dur}d`;
    }

    function recomputePartidaSummary(partidaName) {
      const partRow = rows.find((r) => r.row_type === 'partida' && r.partida === partidaName);
      if (!partRow) return;
      const children = rows.filter((r) => r.row_type === 'task' && r.partida === partidaName);
      if (children.length === 0) return;
      let minS = children[0].startMs;
      let maxE = children[0].endMs;
      for (const c of children) {
        if (c.startMs < minS) minS = c.startMs;
        if (c.endMs > maxE) maxE = c.endMs;
      }
      partRow.startMs = minS;
      partRow.endMs = maxE;
      applyRowVisual(partRow);
    }

    function setDragBand(startIdx, endIdx) {
      dragBand.style.display = 'block';
      dragBand.style.left = `${276 + startIdx * dayW}px`;
      dragBand.style.width = `${Math.max(1, endIdx - startIdx + 1) * dayW}px`;
      for (let i = 0; i < dayHeaderCells.length; i++) {
        dayHeaderCells[i].classList.toggle('is-drag-target', i === startIdx || i === endIdx);
      }
    }

    function clearDragBand() {
      dragBand.style.display = 'none';
      for (const c of dayHeaderCells) c.classList.remove('is-drag-target');
    }

    function startInteraction(e, row, mode) {
      if (e.button !== 0) return;
      e.preventDefault();
      e.stopPropagation();
      hideTooltip();

      isDragging = true;
      const ref = rowRefs.get(row);
      if (ref) {
        ref.bar.classList.add('is-dragging');
        if (mode !== 'move' && mode !== 'shift-partida') {
          ref.bar.classList.add('is-resizing');
        }
      }

      const startClientX = e.clientX;
      const startScrollLeft = scroller.scrollLeft;
      const origStartMs = row.startMs;
      const origEndMs = row.endMs;
      const origStartIdx = Math.round((origStartMs - minMs) / MS_DAY);
      const origEndIdx = Math.round((origEndMs - minMs) / MS_DAY);

      const childSnapshots = mode === 'shift-partida'
        ? rows
            .filter((r) => r.row_type === 'task' && r.partida === row.partida)
            .map((r) => ({ row: r, startMs: r.startMs, endMs: r.endMs }))
        : [];

      let curStartIdx = origStartIdx;
      let curEndIdx = origEndIdx;
      let lastClientX = e.clientX;
      let lastClientY = e.clientY;
      let rafAutoScroll = null;

      const prevSelect = document.body.style.userSelect;
      document.body.style.userSelect = 'none';

      function updateHud(clientX, clientY) {
        const sMs = minMs + curStartIdx * MS_DAY;
        const eMs = minMs + curEndIdx * MS_DAY;
        const dur = Math.max(1, curEndIdx - curStartIdx + 1);
        const deltaMove = curStartIdx - origStartIdx;
        const deltaDur = dur - (origEndIdx - origStartIdx + 1);

        hud.innerHTML = '';
        const mainSpan = document.createElement('span');
        let deltaTxt = '';
        if (mode === 'shift-partida') {
          mainSpan.textContent = `📦 ${utcToDM(sMs)} → ${utcToDM(eMs)} · ${childSnapshots.length} tarea${childSnapshots.length === 1 ? '' : 's'}`;
          deltaTxt = deltaMove === 0 ? 'sin cambio' : `${deltaMove > 0 ? '+' : ''}${deltaMove}d`;
        } else if (mode === 'move') {
          mainSpan.textContent = `📅 ${utcToDM(sMs)} → ${utcToDM(eMs)} · ${dur}d`;
          deltaTxt = deltaMove === 0 ? 'sin cambio' : `${deltaMove > 0 ? '+' : ''}${deltaMove}d`;
        } else {
          mainSpan.textContent = `↔ ${utcToDM(sMs)} → ${utcToDM(eMs)} · ${dur} día${dur === 1 ? '' : 's'}`;
          deltaTxt = deltaDur === 0 ? 'sin cambio' : `${deltaDur > 0 ? '+' : ''}${deltaDur}d`;
        }

        const badge = document.createElement('span');
        badge.className = 'g-hud-delta';
        badge.textContent = deltaTxt;

        const esc = document.createElement('span');
        esc.className = 'g-hud-esc';
        esc.textContent = 'Esc: cancelar';

        hud.append(mainSpan, badge, esc);
        hud.classList.add('is-visible');

        const w = hud.offsetWidth || 240;
        let left = clientX - w / 2;
        left = Math.max(12, Math.min(window.innerWidth - w - 12, left));
        let top = Math.max(12, clientY - 46);
        hud.style.left = `${left}px`;
        hud.style.top = `${top}px`;
      }

      function applyDragAt(clientX, clientY) {
        const dx = (clientX - startClientX) + (scroller.scrollLeft - startScrollLeft);
        const deltaDays = Math.round(dx / dayW);

        if (mode === 'move' || mode === 'shift-partida') {
          const span = origEndIdx - origStartIdx;
          let ns = origStartIdx + deltaDays;
          let ne = ns + span;
          if (ns < 0) {
            ns = 0;
            ne = span;
          }
          if (ne > totalDays - 1) {
            ne = totalDays - 1;
            ns = Math.max(0, ne - span);
          }
          curStartIdx = ns;
          curEndIdx = ne;
        } else if (mode === 'resize-end') {
          curStartIdx = origStartIdx;
          curEndIdx = Math.max(origStartIdx, Math.min(totalDays - 1, origEndIdx + deltaDays));
        } else if (mode === 'resize-start') {
          curEndIdx = origEndIdx;
          curStartIdx = Math.min(origEndIdx, Math.max(0, origStartIdx + deltaDays));
        }

        const newStartMs = minMs + curStartIdx * MS_DAY;
        const newEndMs = minMs + curEndIdx * MS_DAY;
        row.startMs = newStartMs;
        row.endMs = newEndMs;
        applyRowVisual(row);

        if (mode === 'shift-partida') {
          const appliedDelta = curStartIdx - origStartIdx;
          for (const snap of childSnapshots) {
            snap.row.startMs = snap.startMs + appliedDelta * MS_DAY;
            snap.row.endMs = snap.endMs + appliedDelta * MS_DAY;
            applyRowVisual(snap.row);
          }
        } else {
          recomputePartidaSummary(row.partida);
        }

        setDragBand(curStartIdx, curEndIdx);
        updateHud(clientX, clientY);
      }

      function stepAutoScroll() {
        if (!isDragging) return;
        const rect = scroller.getBoundingClientRect();
        const edge = 46;
        const leftBound = rect.left + 276 + edge;
        const rightBound = rect.right - edge;
        let scrolled = false;
        if (lastClientX > rightBound) {
          scroller.scrollLeft += 10;
          scrolled = true;
        } else if (lastClientX < leftBound && lastClientX > rect.left) {
          scroller.scrollLeft -= 10;
          scrolled = true;
        }
        if (scrolled) {
          applyDragAt(lastClientX, lastClientY);
        }
        rafAutoScroll = requestAnimationFrame(stepAutoScroll);
      }

      function restoreOriginal() {
        row.startMs = origStartMs;
        row.endMs = origEndMs;
        applyRowVisual(row);
        if (mode === 'shift-partida') {
          for (const snap of childSnapshots) {
            snap.row.startMs = snap.startMs;
            snap.row.endMs = snap.endMs;
            applyRowVisual(snap.row);
          }
        } else {
          recomputePartidaSummary(row.partida);
        }
      }

      function finish(commit) {
        if (!isDragging) return;
        isDragging = false;
        if (rafAutoScroll) cancelAnimationFrame(rafAutoScroll);
        window.removeEventListener('pointermove', onPointerMove);
        window.removeEventListener('pointerup', onPointerUp);
        window.removeEventListener('pointercancel', onPointerCancel);
        window.removeEventListener('keydown', onKeyDown);
        dragCleanup = null;

        document.body.style.userSelect = prevSelect;
        if (ref) {
          ref.bar.classList.remove('is-dragging', 'is-resizing');
        }
        clearDragBand();
        hud.classList.remove('is-visible');

        const changed = curStartIdx !== origStartIdx || curEndIdx !== origEndIdx;
        if (!commit || !changed) {
          restoreOriginal();
          return;
        }

        savingBadge.classList.add('is-visible');
        if (mode === 'shift-partida') {
          setTriggerValue('move', {
            action: 'shift_partida',
            partida: row.partida,
            delta_dias: curStartIdx - origStartIdx,
            ts: Date.now(),
          });
        } else {
          setTriggerValue('move', {
            action: 'update_task',
            task_idx: row.task_idx,
            partida: row.partida,
            inicio: utcToIso(minMs + curStartIdx * MS_DAY),
            fin: utcToIso(minMs + curEndIdx * MS_DAY),
            ts: Date.now(),
          });
        }
      }

      const onPointerMove = (ev) => {
        lastClientX = ev.clientX;
        lastClientY = ev.clientY;
        applyDragAt(ev.clientX, ev.clientY);
      };
      const onPointerUp = () => finish(true);
      const onPointerCancel = () => finish(false);
      const onKeyDown = (ev) => {
        if (ev.key === 'Escape') {
          ev.preventDefault();
          finish(false);
        }
      };

      window.addEventListener('pointermove', onPointerMove);
      window.addEventListener('pointerup', onPointerUp);
      window.addEventListener('pointercancel', onPointerCancel);
      window.addEventListener('keydown', onKeyDown);
      dragCleanup = () => finish(false);

      applyDragAt(e.clientX, e.clientY);
      rafAutoScroll = requestAnimationFrame(stepAutoScroll);
    }

    // Build all rows
    let seenPartida = 0;
    const taskRowElsByPartida = {};

    for (const row of rows) {
      const isPartida = row.row_type === 'partida';
      const rowEl = document.createElement('div');
      rowEl.className = 'g-row ' + (isPartida ? 'is-partida' : 'is-task');
      if (isPartida) {
        if (seenPartida > 0) rowEl.classList.add('has-sep');
        seenPartida += 1;
      } else {
        if (uiState.collapsed[row.partida]) rowEl.classList.add('is-hidden');
        if (!taskRowElsByPartida[row.partida]) taskRowElsByPartida[row.partida] = [];
        taskRowElsByPartida[row.partida].push(rowEl);
      }

      // Left sticky label cell
      const lblCell = document.createElement('div');
      lblCell.className = 'g-label-cell';
      lblCell.title = isPartida ? `Partida: ${row.partida} (clic para colapsar/expandir)` : row.tarea_full;

      const lblMain = document.createElement('div');
      lblMain.className = 'g-label-main';

      if (isPartida) {
        const caret = document.createElement('span');
        caret.className = 'g-caret';
        caret.textContent = uiState.collapsed[row.partida] ? '▸' : '▾';
        const dot = document.createElement('span');
        dot.className = 'g-dot';
        dot.style.background = row.color;
        const txt = document.createElement('span');
        txt.className = 'g-label-text';
        txt.textContent = row.label;
        lblMain.append(caret, dot, txt);

        lblCell.addEventListener('click', () => {
          const nextCollapsed = !uiState.collapsed[row.partida];
          uiState.collapsed[row.partida] = nextCollapsed;
          caret.textContent = nextCollapsed ? '▸' : '▾';
          const list = taskRowElsByPartida[row.partida] || [];
          for (const el of list) {
            el.classList.toggle('is-hidden', nextCollapsed);
          }
        });
      } else {
        const txt = document.createElement('span');
        txt.className = 'g-label-text';
        txt.textContent = `↳ ${row.label}`;
        lblMain.appendChild(txt);
      }

      const durChip = document.createElement('span');
      durChip.className = 'g-dur-chip';
      lblCell.append(lblMain, durChip);

      // Right track
      const track = document.createElement('div');
      track.className = 'g-track';
      track.style.width = `${trackW}px`;

      // Day columns background
      const gridBg = document.createElement('div');
      gridBg.className = 'g-grid-bg';
      for (let i = 0; i < totalDays; i++) {
        const ms = minMs + i * MS_DAY;
        const dow = new Date(ms).getUTCDay();
        const col = document.createElement('div');
        col.className = 'g-grid-col';
        if (dow === 0 || dow === 6) col.classList.add('is-weekend');
        if (dow === 1 && i > 0) col.classList.add('is-monday');
        if (ms === todayMs) col.classList.add('is-today');
        col.style.width = `${dayW}px`;
        gridBg.appendChild(col);
      }
      track.appendChild(gridBg);

      // Bar element
      const bar = document.createElement('div');
      bar.className = 'g-bar ' + (isPartida ? 'g-bar-partida' : 'g-bar-task');

      if (isPartida) {
        bar.style.background = row.color;
        bar.addEventListener('pointerdown', (e) => startInteraction(e, row, 'shift-partida'));
      } else {
        bar.style.background = hexToRgba(row.color, 0.24);
        bar.style.borderColor = hexToRgba(row.color, 0.65);
        bar.style.color = row.color;

        const stripe = document.createElement('div');
        stripe.className = 'g-bar-stripe';
        stripe.style.background = row.color;

        const hLeft = document.createElement('div');
        hLeft.className = 'g-handle g-handle-left';
        hLeft.title = 'Arrastra para cambiar fecha de inicio';
        hLeft.addEventListener('pointerdown', (e) => startInteraction(e, row, 'resize-start'));

        const hRight = document.createElement('div');
        hRight.className = 'g-handle g-handle-right';
        hRight.title = 'Arrastra para alargar o acortar duración';
        hRight.addEventListener('pointerdown', (e) => startInteraction(e, row, 'resize-end'));

        bar.append(stripe, hLeft, hRight);
        bar.addEventListener('pointerdown', (e) => startInteraction(e, row, 'move'));
      }

      bar.addEventListener('pointerenter', (e) => showTooltip(e, row));
      bar.addEventListener('pointermove', (e) => {
        if (!isDragging && tooltip.classList.contains('is-visible')) {
          positionTooltip(e.clientX, e.clientY);
        }
      });
      bar.addEventListener('pointerleave', hideTooltip);

      const barText = document.createElement('span');
      barText.className = 'g-bar-text';

      track.append(bar, barText);
      rowEl.append(lblCell, track);
      body.appendChild(rowEl);

      rowRefs.set(row, { bar, barText, durChip });
      applyRowVisual(row);
    }

    canvas.append(header, body);
    scroller.appendChild(canvas);

    // Restore horizontal scroll position anchored to the same calendar day
    if (preserveScroll && uiState.scrollAnchorMs !== null) {
      const targetLeft = ((uiState.scrollAnchorMs - minMs) / MS_DAY) * dayW + (uiState.scrollSubPx || 0);
      scroller.scrollLeft = Math.max(0, targetLeft);
    } else if (uiState.scrollAnchorMs !== null) {
      const targetLeft = ((uiState.scrollAnchorMs - minMs) / MS_DAY) * dayW + (uiState.scrollSubPx || 0);
      scroller.scrollLeft = Math.max(0, targetLeft);
    } else {
      // Initial scroll: position right near the first scheduled task (2 days before)
      const firstMs = rows.reduce((acc, r) => Math.min(acc, r.startMs), rows[0].startMs);
      const firstIdx = Math.max(0, Math.round((firstMs - minMs) / MS_DAY) - 2);
      scroller.scrollLeft = firstIdx * dayW;
    }
  }

  renderGrid(false);

  return () => {
    if (dragCleanup) dragCleanup();
    for (const fn of activeCleanupFns) {
      try { fn(); } catch (_) {}
    }
    activeCleanupFns = [];
  };
}
"""


def _obtener_componente_gantt_v2():
    """Devuelve el componente CCv2 registrado una sola vez por hash de definición."""
    if not hasattr(st.components, "v2") or not hasattr(st.components.v2, "component"):
        return None
    sig = hashlib.sha256(
        (_GANTT_HTML + _GANTT_CSS + _GANTT_JS).encode("utf-8")
    ).hexdigest()[:12]
    cache = getattr(sys, "_cota_gantt_v2_cache", None)
    if isinstance(cache, dict) and cache.get("sig") == sig and cache.get("comp") is not None:
        return cache["comp"]
    comp = st.components.v2.component(
        _GANTT_COMPONENT_NAME,
        html=_GANTT_HTML,
        css=_GANTT_CSS,
        js=_GANTT_JS,
        isolate_styles=True,
    )
    setattr(sys, "_cota_gantt_v2_cache", {"sig": sig, "comp": comp})
    return comp


def _asegurar_columnas_fecha_editables(df_tasks: pd.DataFrame) -> None:
    """Garantiza compatibilidad con pandas 3.0 al escribir strings de fecha."""
    for col in ("Inicio", "Fin"):
        if col not in df_tasks.columns:
            df_tasks[col] = ""
        if df_tasks[col].dtype != object:
            df_tasks[col] = df_tasks[col].astype(object)


def _refrescar_editores_obra(proy_name: str, partidas_afectadas: list[str] | None = None) -> None:
    """Invalida caché de tablas de tareas, incrementa contadores y recalcula cruces."""
    for p_nom in (partidas_afectadas or []):
        counter_key = f"c_base_df_tasks_{proy_name}_{p_nom}"
        st.session_state[counter_key] = int(st.session_state.get(counter_key, 0)) + 1
    clear_base_dfs()
    st.session_state.pop("_obra_cruces_cache", None)


def actualizar_fechas_tarea_gantt(
    proy_name: str,
    task_idx: Any,
    nueva_inicio: Any,
    nueva_fin: Any,
) -> dict[str, Any] | None:
    """Actualiza Inicio y Fin de una tarea individual desde el Gantt interactivo."""
    if "tasks" not in st.session_state or st.session_state.tasks is None:
        return None
    df_t = st.session_state.tasks
    try:
        idx_int = int(task_idx)
    except Exception:
        return None
    if idx_int not in df_t.index:
        return None
    if safe_str(df_t.at[idx_int, "Proyecto"]).strip() != safe_str(proy_name).strip():
        return None

    d_ini = parse_date(nueva_inicio)
    d_fin = parse_date(nueva_fin) or d_ini
    if d_ini is None:
        return None
    if d_fin is None or d_fin < d_ini:
        d_fin = d_ini

    _asegurar_columnas_fecha_editables(df_t)
    df_t.at[idx_int, "Inicio"] = d_ini.strftime("%d/%m/%Y")
    df_t.at[idx_int, "Fin"] = d_fin.strftime("%d/%m/%Y")

    part_nom = safe_str(df_t.at[idx_int, "Partida"]).strip()
    tarea_nom = safe_str(df_t.at[idx_int, "Tarea"]).strip()
    _refrescar_editores_obra(proy_name, [part_nom] if part_nom else [])

    return {
        "action": "update_task",
        "task_idx": idx_int,
        "partida": part_nom,
        "tarea": tarea_nom,
        "inicio": d_ini.strftime("%d/%m/%Y"),
        "fin": d_fin.strftime("%d/%m/%Y"),
        "duracion_dias": (d_fin - d_ini).days + 1,
    }


def desplazar_partida_gantt(
    proy_name: str,
    part_name: str,
    delta_dias: Any,
) -> dict[str, Any] | None:
    """Desplaza en bloque todas las tareas con fecha de una Partida por `delta_dias`."""
    if "tasks" not in st.session_state or st.session_state.tasks is None:
        return None
    try:
        delta = int(delta_dias)
    except Exception:
        return None
    if delta == 0:
        return None

    df_t = st.session_state.tasks
    part_clean = safe_str(part_name).strip()
    mask = (
        (df_t["Proyecto"].astype(str).str.strip() == safe_str(proy_name).strip())
        & (df_t["Partida"].astype(str).str.strip() == part_clean)
    )
    indices = df_t[mask].index.tolist()
    if not indices:
        return None

    _asegurar_columnas_fecha_editables(df_t)
    actualizadas = 0
    td = datetime.timedelta(days=delta)
    for idx_t in indices:
        d_i = parse_date(df_t.at[idx_t, "Inicio"])
        d_f = parse_date(df_t.at[idx_t, "Fin"])
        if d_i is None and d_f is None:
            continue
        if d_i is None:
            d_i = d_f
        if d_f is None or d_f < d_i:
            d_f = d_i
        df_t.at[idx_t, "Inicio"] = (d_i + td).strftime("%d/%m/%Y")
        df_t.at[idx_t, "Fin"] = (d_f + td).strftime("%d/%m/%Y")
        actualizadas += 1

    if actualizadas == 0:
        return None

    _refrescar_editores_obra(proy_name, [part_clean])
    return {
        "action": "shift_partida",
        "partida": part_clean,
        "delta_dias": delta,
        "tareas_actualizadas": actualizadas,
    }


def aplicar_evento_gantt(proy_name: str, payload: Any) -> dict[str, Any] | None:
    """Procesa un evento de arrastre/redimensión del Gantt con deduplicación por `ts`."""
    if payload is None:
        return None
    if isinstance(payload, str):
        raw = payload.strip()
        if not raw:
            return None
        try:
            payload = json.loads(raw)
        except Exception:
            return None
    if not isinstance(payload, dict):
        return None

    ts_key = f"_last_gantt_ev_ts_{proy_name}"
    ts_val = payload.get("ts")
    if ts_val is not None and st.session_state.get(ts_key) == ts_val:
        return None

    action = safe_str(payload.get("action")).strip()
    resultado = None
    if action == "update_task":
        resultado = actualizar_fechas_tarea_gantt(
            proy_name,
            payload.get("task_idx"),
            payload.get("inicio"),
            payload.get("fin"),
        )
    elif action == "shift_partida":
        resultado = desplazar_partida_gantt(
            proy_name,
            payload.get("partida", ""),
            payload.get("delta_dias", 0),
        )

    if resultado is not None and ts_val is not None:
        st.session_state[ts_key] = ts_val
    return resultado


def construir_datos_gantt_interactivo(
    proy_name: str,
    df_all_t_proy: pd.DataFrame,
    parts_proy: pd.DataFrame,
) -> dict[str, Any]:
    """Construye el payload serializable para el Cronograma Gantt interactivo."""
    if df_all_t_proy is None or df_all_t_proy.empty:
        return {"project_key": safe_str(proy_name), "rows": [], "partidas_leyenda": []}

    parsed_rows: list[tuple[Any, pd.Series, datetime.date, datetime.date]] = []
    for idx_t, r_t in df_all_t_proy.iterrows():
        d_i = parse_date(r_t.get("Inicio"))
        d_f = parse_date(r_t.get("Fin"))
        if d_i is None and d_f is None:
            continue
        if d_i is None:
            d_i = d_f
        if d_f is None or d_f < d_i:
            d_f = d_i
        parsed_rows.append((idx_t, r_t, d_i, d_f))

    if not parsed_rows:
        return {"project_key": safe_str(proy_name), "rows": [], "partidas_leyenda": []}

    orden_partidas_lista: list[str] = []
    if parts_proy is not None and not parts_proy.empty and "Nombre_Partida" in parts_proy.columns:
        orden_partidas_lista = parts_proy["Nombre_Partida"].dropna().astype(str).tolist()
    for _, r_t, _, _ in parsed_rows:
        p_ex = safe_str(r_t.get("Partida", "")).strip()
        if p_ex and p_ex not in orden_partidas_lista:
            orden_partidas_lista.append(p_ex)

    mapa_color = {
        p_n: PALETA_PARTIDAS_GANTT[i % len(PALETA_PARTIDAS_GANTT)]
        for i, p_n in enumerate(orden_partidas_lista)
    }

    rows_out: list[dict[str, Any]] = []
    partidas_leyenda: list[dict[str, Any]] = []
    all_starts: list[datetime.date] = []
    all_ends: list[datetime.date] = []

    for i_part, p_nom in enumerate(orden_partidas_lista, start=1):
        sub_items = [item for item in parsed_rows if safe_str(item[1].get("Partida", "")).strip() == p_nom.strip()]
        if not sub_items:
            continue

        color_p = mapa_color.get(p_nom, "#C85A32")
        p_limpio = limpiar_nombre_partida(p_nom, i_part)
        ini_min = min(item[2] for item in sub_items)
        fin_max = max(item[3] for item in sub_items)
        dur_p = max(1, (fin_max - ini_min).days + 1)

        all_starts.append(ini_min)
        all_ends.append(fin_max)

        partidas_leyenda.append({
            "index": i_part,
            "partida": p_nom,
            "label": f"{i_part}. {p_limpio}",
            "color": color_p,
            "count": len(sub_items),
        })

        rows_out.append({
            "row_type": "partida",
            "partida": p_nom,
            "label": f"PARTIDA {i_part}: {p_limpio.upper()}",
            "tarea_full": f"RESUMEN {p_nom}",
            "color": color_p,
            "inicio_iso": ini_min.strftime("%Y-%m-%d"),
            "fin_iso": fin_max.strftime("%Y-%m-%d"),
            "duracion_dias": dur_p,
            "task_count": len(sub_items),
        })

        for pos_sub, (idx_t, r_gt, d_i, d_f) in enumerate(sub_items, start=1):
            cod_g = safe_str(r_gt.get("Codigo_Item", "")).strip() or f"{i_part}.{pos_sub:02d}"
            desc_g = extraer_descripcion_tarea(r_gt.get("Tarea", ""), cod_g)
            est_g = safe_str(r_gt.get("Estado", "⏳ Planificado")).strip() or "⏳ Planificado"
            contra_g = safe_str(r_gt.get("Contratista", "")).strip() or "Sin asignar"
            dur_t = max(1, (d_f - d_i).days + 1)
            all_starts.append(d_i)
            all_ends.append(d_f)

            rows_out.append({
                "row_type": "task",
                "task_idx": int(idx_t),
                "partida": p_nom,
                "codigo": cod_g,
                "label": f"{cod_g} {desc_g}",
                "tarea_full": f"{cod_g} - {desc_g}",
                "contratista": contra_g,
                "estado": est_g,
                "color": color_p,
                "inicio_iso": d_i.strftime("%Y-%m-%d"),
                "fin_iso": d_f.strftime("%Y-%m-%d"),
                "duracion_dias": dur_t,
            })

    if not rows_out:
        return {"project_key": safe_str(proy_name), "rows": [], "partidas_leyenda": []}

    min_d = min(all_starts) - datetime.timedelta(days=5)
    max_d = max(all_ends) + datetime.timedelta(days=12)
    if (max_d - min_d).days < 24:
        max_d = min_d + datetime.timedelta(days=24)

    safe_proj_key = re.sub(r"[^a-zA-Z0-9_]", "_", safe_str(proy_name))
    return {
        "project_key": safe_proj_key,
        "min_date": min_d.strftime("%Y-%m-%d"),
        "max_date": max_d.strftime("%Y-%m-%d"),
        "today": datetime.date.today().strftime("%Y-%m-%d"),
        "partidas_leyenda": partidas_leyenda,
        "rows": rows_out,
    }


def _notificar_cambio_gantt(resultado: dict[str, Any]) -> None:
    """Muestra confirmación discreta (toast) del cambio de fechas aplicado."""
    if not resultado:
        return
    if resultado.get("action") == "update_task":
        tarea_txt = safe_str(resultado.get("tarea", "Tarea"))[:42]
        dur = int(resultado.get("duracion_dias", 1))
        msg = f"📅 {tarea_txt}: {resultado.get('inicio')} → {resultado.get('fin')} ({dur}d)"
    elif resultado.get("action") == "shift_partida":
        delta = int(resultado.get("delta_dias", 0))
        signo = "+" if delta > 0 else ""
        n_t = int(resultado.get("tareas_actualizadas", 0))
        msg = f"📦 {resultado.get('partida')}: {n_t} tarea(s) movida(s) ({signo}{delta}d)"
    else:
        return
    if hasattr(st, "toast"):
        st.toast(msg, icon="✅")


def _render_leyenda_gantt(partidas_leyenda: list[dict[str, Any]]) -> None:
    chips_html = []
    for item in partidas_leyenda:
        color_p = item["color"]
        lbl = html_lib.escape(str(item["label"]))
        cnt = int(item["count"])
        sufijo = "tarea" if cnt == 1 else "tareas"
        chips_html.append(
            f"<span style='display:inline-flex; align-items:center; gap:6px; background:#FFFFFF; border:1px solid #DFD9CE; "
            f"border-left:5px solid {color_p}; border-radius:6px; padding:4px 10px; font-size:12px; font-weight:600; color:#262320;'>"
            f"<span style='width:10px; height:10px; border-radius:2px; background:{color_p}; display:inline-block;'></span>"
            f"{lbl} "
            f"<span style='font-size:11px; color:#6E665E; font-weight:500;'>({cnt} {sufijo})</span>"
            f"</span>"
        )

    chips_joined = "".join(chips_html)
    html_leyenda = (
        "<div style='background:#FAF8F5; border:1px solid #DFD9CE; border-radius:10px; padding:10px 14px; margin-bottom:10px;'>"
        "  <div style='display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:10px; margin-bottom:8px;'>"
        "    <div style='font-size:11.5px; font-weight:700; color:#262320; text-transform:uppercase; letter-spacing:0.4px;'>"
        "      🎨 Leyenda de Partidas (Color por Partida):"
        "    </div>"
        "    <div style='display:flex; flex-wrap:wrap; align-items:center; gap:10px; font-size:11.5px; color:#4A453E; background:#EFECE6; padding:4px 10px; border-radius:6px;'>"
        "      <span><b>Estados en barra:</b></span>"
        "      <span>⏳ Planificado</span>"
        "      <span>🔨 En Proceso</span>"
        "      <span>✅ Completado</span>"
        "      <span>⚠️ Retrasado</span>"
        "      <span style='color:#6E665E;'>|</span>"
        "      <span><b>■</b> Barra intensa = Partida (arrastrable en bloque)</span>"
        "      <span><b>↳</b> Barra clara = Tarea (mover y redimensionar)</span>"
        "    </div>"
        "  </div>"
        f"  <div style='display:flex; flex-wrap:wrap; gap:8px;'>{chips_joined}</div>"
        "</div>"
    )
    st.markdown(html_leyenda, unsafe_allow_html=True)


def render_gantt_interactivo(
    proy_name: str,
    df_all_t_proy: pd.DataFrame,
    parts_proy: pd.DataFrame,
) -> None:
    """Renderiza el Cronograma Gantt interactivo y sincroniza cambios con `st.session_state.tasks`."""
    if df_all_t_proy is None or df_all_t_proy.empty:
        st.caption("No hay tareas registradas en este proyecto.")
        return

    gantt_data = construir_datos_gantt_interactivo(proy_name, df_all_t_proy, parts_proy)
    if not gantt_data.get("rows"):
        st.caption(
            "💡 Asigna fechas de **Inicio** y **Fin** a las tareas abajo (o usa el botón **📅 Auto-asignar fechas**) "
            "para visualizar las barras en el Cronograma Gantt."
        )
        return

    _render_leyenda_gantt(gantt_data.get("partidas_leyenda", []))

    comp = _obtener_componente_gantt_v2()
    if comp is None:
        st.info("Actualiza Streamlit (>= 1.51) para habilitar la edición interactiva directa en el Gantt.")
        return

    safe_key = re.sub(r"[^a-zA-Z0-9_]", "_", safe_str(proy_name))
    comp_key = f"gantt_v2_{safe_key}"

    def _on_gantt_move() -> None:
        state_obj = st.session_state.get(comp_key)
        payload = None
        if isinstance(state_obj, dict):
            payload = state_obj.get("move")
        elif state_obj is not None:
            payload = getattr(state_obj, "move", None)
        if payload:
            res = aplicar_evento_gantt(proy_name, payload)
            if res:
                _notificar_cambio_gantt(res)

    result = comp(
        key=comp_key,
        data=gantt_data,
        width="stretch",
        height="content",
        on_move_change=_on_gantt_move,
    )

    # Respaldo idempotente en caso de que el trigger no se haya procesado en el callback
    move_payload = getattr(result, "move", None) if result is not None else None
    if move_payload:
        res_fallback = aplicar_evento_gantt(proy_name, move_payload)
        if res_fallback:
            _notificar_cambio_gantt(res_fallback)
            st.rerun()
