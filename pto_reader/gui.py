"""Окно запуска проверки (Windows, без командной строки и без Claude Code).

Запуск: «Проверить_документы.bat» (двойной щелчок) или pythonw -m pto_reader.gui.
Выбор папки объекта → «Проверить» → ход работы → «Открыть заключение / реестр / папку». Оригиналы только читаются;
результат пишется в новую папку рядом с объектом (…_проверка_ГГГГММДД_ЧЧММ) или в выбранную."""
import datetime, os, queue, sys, threading, traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def gui_summary(result):
    """Текст итога в окне: пункты заключения по статусам (как в Word/Excel), без технических сигналов ядра.
    Исходные ID — в приложении (Excel «Сигналы системы», Техническое_приложение.md)."""
    from pto_reader.report import SECTIONS, object_title, coverage_lines, final_line
    groups = result.get("пункты_заключения") or []
    out = [f"\nОБЪЕКТ: {object_title(result)}"] + coverage_lines(result) + [
           f"ИТОГ: пунктов {len(groups)}; не проверено автоматически: {result['проверки']['не_проверено']}",
           "Исходные файлы не изменены: " + ("да" if result.get("исходники_не_изменены") else "НЕТ — проверьте папку!")]
    for e in result.get("ошибки_отчётов") or []:
        out.append(f"ВНИМАНИЕ: отчёт не записан ({e}) — закройте файл в Word/Excel и повторите проверку в новую папку")
    for stv, title in SECTIONS:
        gs = [g for g in groups if g["статус"] == stv]
        if gs:
            out.append(f"\n{title} ({len(gs)}):")
            out += [f"  {g['№']}. {g['тема']} — {g['суть']}" for g in gs]
    rv = result.get("рецензирование")
    if rv:
        pf = rv.get("по_файлам", {})
        nn = len({(x["документ"], x["поле"]) for x in rv["не_размещено"]})
        out.append(f"\nДокументы с замечаниями (полный комплект, {len(rv['файлы'])} файлов): с замечаниями — "
                   f"{pf.get('С замечаниями', 0)}, без выявленных замечаний — {pf.get('Без выявленных замечаний', 0)}, "
                   f"проверены частично — {pf.get('Проверен частично', 0)}, не проверены — {pf.get('Не проверен', 0)}; "
                   f"отметок {rv['отметок']}; замечаний только в "
                   f"реестре: {nn}")
        if not rv.get("готово", True):
            out.append("ВНИМАНИЕ: контроль полноты комплекта не пройден — см. реестр, лист «Комплект документов»")
    out.append("\n" + final_line(groups, result))
    out.append("\nПодробности и доказательства — «Открыть заключение» / «Открыть реестр».\n")
    return "\n".join(out)


def main():
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
    from pto_reader.pipeline import run
    from pto_core.util import PtoError

    win = tk.Tk()
    win.title("Claude ПТО 1.4 — проверка исполнительной документации (P1-MVP.4)")
    win.geometry("860x560")
    obj, out, eng = tk.StringVar(), tk.StringVar(), tk.StringVar(value="инженер ПТО")
    q = queue.Queue()
    state = {"result": None}

    frm = ttk.Frame(win, padding=10)
    frm.pack(fill="both", expand=True)
    ttk.Label(frm, text="Папка с документами объекта (PDF, DOCX, XLSX — только чтение):").grid(row=0, column=0, sticky="w")
    ttk.Entry(frm, textvariable=obj, width=90).grid(row=1, column=0, sticky="we")

    def pick_obj():
        p = filedialog.askdirectory(title="Папка объекта")
        if p:
            obj.set(p)
            stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M")
            out.set(str(Path(p).parent / f"{Path(p).name}_проверка_{stamp}"))
    ttk.Button(frm, text="Выбрать…", command=pick_obj).grid(row=1, column=1, padx=5)
    ttk.Label(frm, text="Папка результата (будет создана, вне папки объекта):").grid(row=2, column=0, sticky="w", pady=(8, 0))
    ttk.Entry(frm, textvariable=out, width=90).grid(row=3, column=0, sticky="we")

    def pick_out():
        p = filedialog.askdirectory(title="Где создать папку результата")
        if p:
            out.set(str(Path(p) / f"проверка_{datetime.datetime.now():%Y%m%d_%H%M}"))
    ttk.Button(frm, text="Выбрать…", command=pick_out).grid(row=3, column=1, padx=5)
    ttk.Label(frm, text="Инженер (кто запускает проверку):").grid(row=4, column=0, sticky="w", pady=(8, 0))
    ttk.Entry(frm, textvariable=eng, width=40).grid(row=5, column=0, sticky="w")

    log = tk.Text(frm, height=18, wrap="word")
    log.grid(row=7, column=0, columnspan=2, sticky="nsew", pady=8)
    frm.rowconfigure(7, weight=1)
    frm.columnconfigure(0, weight=1)
    bar = ttk.Progressbar(frm, mode="indeterminate")
    bar.grid(row=8, column=0, columnspan=2, sticky="we")
    btns = ttk.Frame(frm)
    btns.grid(row=9, column=0, columnspan=2, sticky="we", pady=6)

    def say(m):
        q.put(("log", m))

    def work():
        try:
            r = run(obj.get(), out.get(), eng.get().strip() or "инженер ПТО", progress=say)
            q.put(("done", r))
        except PtoError as e:
            q.put(("err", str(e)))
        except Exception as e:  # непредвиденная ошибка — текст для передачи разработчику
            q.put(("err", f"{e}\n\n{traceback.format_exc()}"))

    def start():
        if not obj.get() or not Path(obj.get()).is_dir():
            messagebox.showerror("Папка не выбрана", "Выберите папку с документами объекта")
            return
        if not out.get():
            messagebox.showerror("Нет папки результата", "Укажите папку результата")
            return
        go.state(["disabled"])
        log.delete("1.0", "end")
        bar.start(12)
        threading.Thread(target=work, daemon=True).start()

    def open_path(key):
        r = state["result"]
        if r and key in r.get("отчёты", {}):
            os.startfile(r["отчёты"][key])
        elif r and key == "folder":
            os.startfile(str(Path(out.get())))
        elif r and key == "review" and r.get("рецензирование"):
            p = Path(r["рецензирование"]["папка"])
            os.startfile(str(p if p.is_dir() else Path(out.get())))

    go = ttk.Button(btns, text="Проверить", command=start)
    go.pack(side="left")
    ttk.Button(btns, text="Открыть заключение (Word)", command=lambda: open_path("word")).pack(side="left", padx=4)
    ttk.Button(btns, text="Открыть реестр (Excel)", command=lambda: open_path("excel")).pack(side="left", padx=4)
    ttk.Button(btns, text="Открыть документы с замечаниями",
               command=lambda: open_path("review")).pack(side="left", padx=4)
    ttk.Button(btns, text="Открыть папку результата", command=lambda: open_path("folder")).pack(side="left", padx=4)

    def poll():
        try:
            while True:
                kind, x = q.get_nowait()
                if kind == "log":
                    log.insert("end", x + "\n")
                    log.see("end")
                elif kind == "done":
                    bar.stop()
                    go.state(["!disabled"])
                    state["result"] = x
                    log.insert("end", gui_summary(x))  # пункты заключения, а не сигналы ядра
                    log.see("end")
                elif kind == "err":
                    bar.stop()
                    go.state(["!disabled"])
                    log.insert("end", "\nОШИБКА: " + x + "\n")
                    messagebox.showerror("Проверка не выполнена", x[:800])
        except queue.Empty:
            pass
        win.after(150, poll)
    poll()
    win.mainloop()


if __name__ == "__main__":
    main()
