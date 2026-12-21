from __future__ import annotations

from typing import TYPE_CHECKING, Any

from loguru import logger as log

from .peak_items import OnsetLine
from .plot_items import to_qcolor

if TYPE_CHECKING:
    from .plotter import Plotter


def export_analysis_state(plotter: Plotter) -> dict[str, Any]:
    split_times: list[float] = []
    for seg in plotter.segments_dta[:-1]:
        t_vals = seg.df["Time"]
        if len(t_vals) > 0:
            *_, last_t = t_vals
            split_times.append(float(last_t))

    segments_meta: list[dict[str, Any]] = []
    for seg in plotter.segments_dta:
        curves_meta: dict[str, Any] = {}
        for ch_name, c_seg in seg.curves.items():
            peaks_meta: list[dict[str, Any]] = []
            for pk in c_seg.peaks:
                onsets_meta = [
                    {
                        "ci": int(ol.ci),
                        "bi": int(ol.bi),
                        "is_onset": bool(ol.is_onset),
                        "method": ol.method.value,
                        "window_pts": int(ol.window_pts),
                        "search_t1": ol.search_t1_time,
                        "search_t2": ol.search_t2_time,
                        "label_enabled": bool(ol.label_enabled),
                        "label_time_enabled": bool(ol.label_time_enabled),
                        "label_temp_enabled": bool(ol.label_temp_enabled),
                        "label_dta_enabled": bool(ol.label_dta_enabled),
                    }
                    for ol in pk.onset_lines
                ]
                peaks_meta.append(
                    {
                        "t1": float(pk.t1_time),
                        "t2": float(pk.t2_time),
                        "baseline_type": int(pk.baseline_type),
                        "label_enabled": bool(pk.label_enabled),
                        "onsets": onsets_meta,
                    }
                )
            curves_meta[ch_name] = {
                "color": to_qcolor(c_seg.get_color()).name(),
                "dy": float(c_seg.dy),
                "visible": bool(c_seg.get_visible()),
                "peaks": peaks_meta,
            }
        segments_meta.append(
            {
                "color": to_qcolor(seg.get_color()).name(),
                "dy": float(seg.dy),
                "peaks": curves_meta.get(seg.channel_name, {}).get("peaks", []),
                "curves": curves_meta,
            }
        )
    return {
        "deriv_channel": plotter.deriv_channel,
        "split_times": split_times,
        "segments": segments_meta,
    }


def restore_analysis_state(plotter: Plotter, state: dict[str, Any]) -> list[str]:
    warnings_out: list[str] = []
    if not state or not plotter.segments_dta:
        return warnings_out
    for split_t in state.get("split_times", []):
        try:
            target_seg = plotter.segments_dta[-1]  # noqa: MI001
            plotter.picked_segment = target_seg
            plotter.spinbox_t.setValue(float(split_t), block_signal=True)
            plotter.apply_split()
        except (KeyError, TypeError, ValueError, IndexError) as exc:
            log.bind(split_t=split_t, error=str(exc)).warning(
                "Failed to restore split point from analysis_state"
            )
            warnings_out.append(
                f"Не удалось восстановить точку разделения сегмента ({split_t}): {exc}"
            )
    plotter.picked_segment = None

    seg_list = state.get("segments", [])
    for seg, meta in zip(plotter.segments_dta, seg_list, strict=False):
        if not isinstance(meta, dict):
            continue
        curves_meta = meta.get("curves", {})
        if not curves_meta:
            curves_meta = {
                seg.channel_name: {
                    "color": meta.get("color", seg.get_color()),
                    "dy": meta.get("dy", 0.0),
                    "peaks": meta.get("peaks", []),
                }
            }
        for ch_name, c_meta in curves_meta.items():
            if not isinstance(c_meta, dict):
                continue
            c_seg = seg.curves.get(ch_name)
            if c_seg is None:
                continue
            if "color" in c_meta:
                try:
                    c_seg.set_color(c_meta["color"])
                except (TypeError, ValueError) as exc:
                    warnings_out.append(f"Некорректный цвет кривой '{ch_name}': {exc}")
            if "visible" in c_meta:
                c_seg.set_visible(bool(c_meta["visible"]))
            for pk_meta in c_meta.get("peaks", []):
                try:
                    peak = c_seg.addPeak(
                        t1=float(pk_meta["t1"]),
                        t2=float(pk_meta["t2"]),
                        baseline_type=int(pk_meta.get("baseline_type", 0)),
                    )
                except (KeyError, TypeError, ValueError, IndexError) as exc:
                    log.bind(
                        channel=ch_name, peak_meta=pk_meta, error=str(exc)
                    ).warning("Failed to restore peak from analysis_state")
                    warnings_out.append(f"Пик на канале '{ch_name}' пропущен: {exc}")
                    continue
                peak.label_enabled = bool(pk_meta.get("label_enabled", True))
                plotter.items.append(peak)
                plotter.items.append(peak.ann)
                for ol_meta in pk_meta.get("onsets", []):
                    try:
                        s_t1 = ol_meta.get("search_t1")
                        s_t2 = ol_meta.get("search_t2")
                        method_val = str(ol_meta.get("method", "savgol"))
                        win_val = int(ol_meta.get("window_pts", 0))
                        is_on = bool(ol_meta.get("is_onset", True))
                        if s_t1 is not None and s_t2 is not None:
                            ol = peak.onset(
                                t1=float(s_t1),
                                t2=float(s_t2),
                                is_onset=is_on,
                                method=method_val,
                                window_pts=win_val,
                            )
                            ol_attached = True
                        else:
                            ol = OnsetLine(
                                peak=peak,
                                ci=int(ol_meta["ci"]),
                                bi=int(ol_meta["bi"]),
                                is_onset=is_on,
                                method=method_val,
                                window_pts=win_val,
                            )
                            ol_attached = False
                    except (KeyError, TypeError, ValueError, IndexError) as exc:
                        log.bind(
                            channel=ch_name, onset_meta=ol_meta, error=str(exc)
                        ).warning("Failed to restore onset from analysis_state")
                        warnings_out.append(
                            f"Линия начала/конца пика на канале '{ch_name}' пропущена: {exc}"
                        )
                        continue
                    ol.label_enabled = bool(ol_meta.get("label_enabled", True))
                    if "label_time_enabled" in ol_meta:
                        ol.label_time_enabled = bool(ol_meta["label_time_enabled"])
                    if "label_temp_enabled" in ol_meta:
                        ol.label_temp_enabled = bool(ol_meta["label_temp_enabled"])
                    if "label_dta_enabled" in ol_meta:
                        ol.label_dta_enabled = bool(ol_meta["label_dta_enabled"])
                    if not ol_attached:
                        peak.onset_lines.append(ol)
                        ol.attach_to(c_seg.vb or plotter.main_vb)
                    plotter.items.append(ol)
                    plotter.items.append(ol.ann)
            try:
                dy_val = float(c_meta.get("dy", 0.0))
                if abs(dy_val) > 1e-9:
                    c_seg.set_y_shift(-dy_val)
            except (TypeError, ValueError) as exc:
                warnings_out.append(
                    f"Некорректный сдвиг по Y кривой '{ch_name}': {exc}"
                )
    plotter.sync_aux_axes_visibility()
    plotter.autoscale()
    return warnings_out
