# Сообщение «нет окружения читателя» для Проверить_документы.bat (файл в UTF-8 с BOM для PowerShell 5.1).
Add-Type -AssemblyName System.Windows.Forms
$m = "Не найдено окружение читателя: C:\PTO-AI\Claude_PTO_1.4_env`n`n" +
     "Установка (один раз):`n" +
     "  python -m venv C:\PTO-AI\Claude_PTO_1.4_env`n" +
     "  C:\PTO-AI\Claude_PTO_1.4_env\Scripts\python.exe -m pip install -r C:\PTO-AI\Claude_PTO_1.4
equirements_p1.txt`n" +
     "и Tesseract OCR 5 с языком rus (для сканов)."
[System.Windows.Forms.MessageBox]::Show($m, "Claude ПТО — проверка документов") | Out-Null
