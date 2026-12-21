Dim fso, sh, d
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
d = fso.GetParentFolderName(WScript.ScriptFullName)
sh.Run """" & d & "\monthly_run_if_due.bat""", 0, False
