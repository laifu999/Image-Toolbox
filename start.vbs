Option Explicit

Dim files, shell, root, python, main, command, argument, launcher
Set files = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
root = files.GetParentFolderName(WScript.ScriptFullName)
python = files.BuildPath(root, ".venv\Scripts\pythonw.exe")
main = files.BuildPath(root, "main.py")

If Not files.FileExists(python) Then
    MsgBox "Run install.bat before starting Image Toolbox.", vbExclamation, "Image Toolbox"
    WScript.Quit 1
End If

command = QuoteArgument(main)
For Each argument In WScript.Arguments
    command = command & " " & QuoteArgument(argument)
Next
Set launcher = CreateObject("Shell.Application")
launcher.ShellExecute python, command, shell.CurrentDirectory, "open", 1

Function QuoteArgument(value)
    Dim result, index, character, slashes
    result = Chr(34)
    slashes = 0
    For index = 1 To Len(value)
        character = Mid(value, index, 1)
        If character = "\" Then
            slashes = slashes + 1
        Else
            If character = Chr(34) Then slashes = slashes * 2 + 1
            result = result & String(slashes, "\") & character
            slashes = 0
        End If
    Next
    QuoteArgument = result & String(slashes * 2, "\") & Chr(34)
End Function
