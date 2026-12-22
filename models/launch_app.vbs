' 个人财务看板 —— 启动器：优先独立 exe，其次源码运行
Dim fso, sh, base, py, exe
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
base = fso.GetParentFolderName(WScript.ScriptFullName)

exe = fso.GetParentFolderName(base) & "\app\Prisvest\Prisvest.exe"
If fso.FileExists(exe) Then
  sh.Run """" & exe & """", 0, False
  WScript.Quit
End If

exe = fso.GetParentFolderName(base) & "\app\FinanceBoard\FinanceBoard.exe"
If fso.FileExists(exe) Then
  sh.Run """" & exe & """", 0, False
  WScript.Quit
End If

py = sh.ExpandEnvironmentStrings("%LOCALAPPDATA%") & "\FinanceModel\venv\Scripts\pythonw.exe"
If Not fso.FileExists(py) Then
  MsgBox "运行环境缺失，请先运行 models\setup.bat", 48, "Prisvest"
  WScript.Quit 1
End If
sh.Run """" & py & """ -I """ & base & "\app.py""", 0, False
