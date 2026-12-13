# C++ Studio

**C++ Studio** is a lightweight C++ IDE written in Python and Tkinter, with a clean interface inspired by Visual Studio. It gives you a simple place to write, compile and run C++ programs without a heavy IDE.

<img width="1917" height="1017" alt="C++ Studio screenshot" src="https://github.com/user-attachments/assets/84d861ea-e6a2-4c0d-9532-f9fa9aeb4492" />

## Features

- **Code editor**: syntax highlighting, line numbers, current-line and bracket highlighting, auto-indentation and automatic bracket closing
- **Tabbed interface**: work on several source files at once
- **Find & Replace**: plain text or regular expressions, plus Go to Line
- **Compilation**: build with g++ in Debug or Release mode, with a clickable list of errors and warnings
- **Interactive console**: run programs and interact with stdin, stdout and stderr
- **File input/output**: read stdin from the console, an Input tab or a file; send stdout to the console, a file or both. Relative paths resolve next to the source file, so `freopen("input.txt", "r", stdin)` and `ifstream` work as expected
- **Code formatting**: uses clang-format (Microsoft style) if installed, otherwise a built-in formatter
- **Customizable interface**: dark and light themes, zoom and adjustable font size
- **Windows integration**: custom icon and its own taskbar identity, so it can be pinned to the taskbar and Start menu

## Requirements

- Python 3.8 or newer with Tkinter
  - Debian/Ubuntu: `sudo apt install python3-tk`
- g++ on your `PATH` (or set its location in **Tools > Options**)
- PyInstaller, only if you want to build the `.exe` (`build_exe.bat` installs it for you)
- Optional: clang-format for document formatting

## Getting Started

### Run from source

```bash
python cpp_studio.pyw [file.cpp ...]
```

On Windows you can also double-click `cpp_studio.pyw`. Keep `icon.ico` in the same folder.

### Build a Windows executable

1. Install Python (tick **Add Python to PATH**) and make sure Tkinter is available.
2. Install the g++ compiler (for example MinGW-w64) and add it to your `PATH`.
3. Download or clone this repository.
4. Run `build_exe.bat`. It installs PyInstaller and creates the program.
5. Your executable is at `dist\CppStudio.exe`. Move it to a permanent folder.

### Pin to the taskbar and Start menu

- Right-click `CppStudio.exe` and choose **Pin to taskbar** or **Pin to Start**, or
- Create a shortcut to it in `C:\Users\<USER>\AppData\Roaming\Microsoft\Windows\Start Menu\Programs`. It then appears in the Start menu, where you can pin it to Start and the taskbar.

> Some antivirus programs flag PyInstaller executables as false positives. If that happens, allow the file or run `cpp_studio.pyw` directly.

## Keyboard Shortcuts

| Shortcut | Action |
|---|---|
| F5 | Build and run |
| Ctrl + F5 | Run without building |
| F7 | Build |
| Shift + F5 | Stop program |
| Ctrl + N | New file |
| Ctrl + O | Open file |
| Ctrl + S | Save file |
| Ctrl + F | Find and replace |
| Ctrl + G | Go to line |
| Ctrl + / | Toggle line comment |
| Shift + Alt + F | Format document |
| Ctrl + mouse wheel (or Ctrl + / - / 0) | Zoom |

## Project Structure

| File | Purpose |
|---|---|
| `cpp_studio.pyw` | The IDE (single file) |
| `icon.ico` | Application icon |
| `build_exe.bat` | Builds `CppStudio.exe` with PyInstaller |

## Technologies

Python, Tkinter, C++, g++, PyInstaller

## Development

This project was developed by me with assistance from AI tools ([Claude](https://claude.ai) by Anthropic), which were used for debugging, code improvements, the application icon and Windows integration, and development support.

## License

Add a `LICENSE` file (for example MIT).

---

**C++ Studio: a simple and practical environment for C++ development.**
