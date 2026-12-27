; Kazetofon-K1 Windows 10/11 Default Audio Player & File Associations Hook
; Registers HKLM\SOFTWARE\RegisteredApplications + Capabilities\FileAssociations
; so Kazetofon-K1 appears natively in Windows Settings -> Default Apps and
; Explorer "Open with", opening double-clicked audio files directly.

!macro KAZETOFON_REG_EXT EXT PROGID
  WriteRegStr HKLM "Software\Kazetofon-K1\Capabilities\FileAssociations" ".${EXT}" "${PROGID}"
  WriteRegStr HKLM "Software\Classes\.${EXT}\OpenWithProgids" "${PROGID}" ""
  WriteRegStr HKLM "Software\Classes\Applications\${MAINBINARYNAME}.exe\SupportedTypes" ".${EXT}" ""
!macroend

!macro KAZETOFON_UNREG_EXT EXT PROGID
  DeleteRegValue HKLM "Software\Classes\.${EXT}\OpenWithProgids" "${PROGID}"
!macroend

!macro NSIS_HOOK_POSTINSTALL
  ; Audio ProgID
  WriteRegStr HKLM "Software\Classes\KazetofonK1.Audio" "" "Kazetofon-K1 Audio File"
  WriteRegStr HKLM "Software\Classes\KazetofonK1.Audio\DefaultIcon" "" "$\"$INSTDIR\${MAINBINARYNAME}.exe$\",0"
  WriteRegStr HKLM "Software\Classes\KazetofonK1.Audio\shell\open" "" "Otvori u Kazetofon-K1"
  WriteRegStr HKLM "Software\Classes\KazetofonK1.Audio\shell\open\command" "" "$\"$INSTDIR\${MAINBINARYNAME}.exe$\" $\"%1$\""

  ; Playlist ProgID
  WriteRegStr HKLM "Software\Classes\KazetofonK1.Playlist" "" "Kazetofon-K1 Audio Playlist"
  WriteRegStr HKLM "Software\Classes\KazetofonK1.Playlist\DefaultIcon" "" "$\"$INSTDIR\${MAINBINARYNAME}.exe$\",0"
  WriteRegStr HKLM "Software\Classes\KazetofonK1.Playlist\shell\open" "" "Otvori playlistu u Kazetofon-K1"
  WriteRegStr HKLM "Software\Classes\KazetofonK1.Playlist\shell\open\command" "" "$\"$INSTDIR\${MAINBINARYNAME}.exe$\" $\"%1$\""

  ; Applications entry for Windows Explorer "Open with"
  WriteRegStr HKLM "Software\Classes\Applications\${MAINBINARYNAME}.exe" "FriendlyAppName" "Kazetofon-K1"
  WriteRegStr HKLM "Software\Classes\Applications\${MAINBINARYNAME}.exe\DefaultIcon" "" "$\"$INSTDIR\${MAINBINARYNAME}.exe$\",0"
  WriteRegStr HKLM "Software\Classes\Applications\${MAINBINARYNAME}.exe\shell\open" "" "Otvori u Kazetofon-K1"
  WriteRegStr HKLM "Software\Classes\Applications\${MAINBINARYNAME}.exe\shell\open\command" "" "$\"$INSTDIR\${MAINBINARYNAME}.exe$\" $\"%1$\""

  ; Windows 10/11 RegisteredApplications Capabilities (enables Settings -> Default Apps)
  WriteRegStr HKLM "Software\Kazetofon-K1\Capabilities" "ApplicationName" "Kazetofon-K1"
  WriteRegStr HKLM "Software\Kazetofon-K1\Capabilities" "ApplicationDescription" "Kazetofon-K1 Stereo Cassette Deck — audio player za sve audio formate"
  WriteRegStr HKLM "Software\RegisteredApplications" "Kazetofon-K1" "Software\Kazetofon-K1\Capabilities"

  ; Register all supported audio extensions
  !insertmacro KAZETOFON_REG_EXT "mp3"  "KazetofonK1.Audio"
  !insertmacro KAZETOFON_REG_EXT "flac" "KazetofonK1.Audio"
  !insertmacro KAZETOFON_REG_EXT "wav"  "KazetofonK1.Audio"
  !insertmacro KAZETOFON_REG_EXT "ogg"  "KazetofonK1.Audio"
  !insertmacro KAZETOFON_REG_EXT "oga"  "KazetofonK1.Audio"
  !insertmacro KAZETOFON_REG_EXT "opus" "KazetofonK1.Audio"
  !insertmacro KAZETOFON_REG_EXT "aac"  "KazetofonK1.Audio"
  !insertmacro KAZETOFON_REG_EXT "m4a"  "KazetofonK1.Audio"
  !insertmacro KAZETOFON_REG_EXT "wma"  "KazetofonK1.Audio"
  !insertmacro KAZETOFON_REG_EXT "aiff" "KazetofonK1.Audio"
  !insertmacro KAZETOFON_REG_EXT "aif"  "KazetofonK1.Audio"
  !insertmacro KAZETOFON_REG_EXT "alac" "KazetofonK1.Audio"
  !insertmacro KAZETOFON_REG_EXT "ape"  "KazetofonK1.Audio"
  !insertmacro KAZETOFON_REG_EXT "wv"   "KazetofonK1.Audio"
  !insertmacro KAZETOFON_REG_EXT "mka"  "KazetofonK1.Audio"
  !insertmacro KAZETOFON_REG_EXT "ac3"  "KazetofonK1.Audio"
  !insertmacro KAZETOFON_REG_EXT "dts"  "KazetofonK1.Audio"
  !insertmacro KAZETOFON_REG_EXT "caf"  "KazetofonK1.Audio"
  !insertmacro KAZETOFON_REG_EXT "amr"  "KazetofonK1.Audio"
  !insertmacro KAZETOFON_REG_EXT "mp2"  "KazetofonK1.Audio"
  !insertmacro KAZETOFON_REG_EXT "mp1"  "KazetofonK1.Audio"

  ; Register playlist extensions
  !insertmacro KAZETOFON_REG_EXT "m3u"  "KazetofonK1.Playlist"
  !insertmacro KAZETOFON_REG_EXT "m3u8" "KazetofonK1.Playlist"
  !insertmacro KAZETOFON_REG_EXT "pls"  "KazetofonK1.Playlist"

  ; Refresh Windows Explorer file association cache immediately
  System::Call 'Shell32::SHChangeNotify(i 0x8000000, i 0, i 0, i 0)'
!macroend

!macro NSIS_HOOK_POSTUNINSTALL
  DeleteRegValue HKLM "Software\RegisteredApplications" "Kazetofon-K1"
  DeleteRegKey HKLM "Software\Kazetofon-K1"
  DeleteRegKey HKLM "Software\Classes\KazetofonK1.Audio"
  DeleteRegKey HKLM "Software\Classes\KazetofonK1.Playlist"
  DeleteRegKey HKLM "Software\Classes\Applications\${MAINBINARYNAME}.exe"

  !insertmacro KAZETOFON_UNREG_EXT "mp3"  "KazetofonK1.Audio"
  !insertmacro KAZETOFON_UNREG_EXT "flac" "KazetofonK1.Audio"
  !insertmacro KAZETOFON_UNREG_EXT "wav"  "KazetofonK1.Audio"
  !insertmacro KAZETOFON_UNREG_EXT "ogg"  "KazetofonK1.Audio"
  !insertmacro KAZETOFON_UNREG_EXT "oga"  "KazetofonK1.Audio"
  !insertmacro KAZETOFON_UNREG_EXT "opus" "KazetofonK1.Audio"
  !insertmacro KAZETOFON_UNREG_EXT "aac"  "KazetofonK1.Audio"
  !insertmacro KAZETOFON_UNREG_EXT "m4a"  "KazetofonK1.Audio"
  !insertmacro KAZETOFON_UNREG_EXT "wma"  "KazetofonK1.Audio"
  !insertmacro KAZETOFON_UNREG_EXT "aiff" "KazetofonK1.Audio"
  !insertmacro KAZETOFON_UNREG_EXT "aif"  "KazetofonK1.Audio"
  !insertmacro KAZETOFON_UNREG_EXT "alac" "KazetofonK1.Audio"
  !insertmacro KAZETOFON_UNREG_EXT "ape"  "KazetofonK1.Audio"
  !insertmacro KAZETOFON_UNREG_EXT "wv"   "KazetofonK1.Audio"
  !insertmacro KAZETOFON_UNREG_EXT "mka"  "KazetofonK1.Audio"
  !insertmacro KAZETOFON_UNREG_EXT "ac3"  "KazetofonK1.Audio"
  !insertmacro KAZETOFON_UNREG_EXT "dts"  "KazetofonK1.Audio"
  !insertmacro KAZETOFON_UNREG_EXT "caf"  "KazetofonK1.Audio"
  !insertmacro KAZETOFON_UNREG_EXT "amr"  "KazetofonK1.Audio"
  !insertmacro KAZETOFON_UNREG_EXT "mp2"  "KazetofonK1.Audio"
  !insertmacro KAZETOFON_UNREG_EXT "mp1"  "KazetofonK1.Audio"
  !insertmacro KAZETOFON_UNREG_EXT "m3u"  "KazetofonK1.Playlist"
  !insertmacro KAZETOFON_UNREG_EXT "m3u8" "KazetofonK1.Playlist"
  !insertmacro KAZETOFON_UNREG_EXT "pls"  "KazetofonK1.Playlist"

  System::Call 'Shell32::SHChangeNotify(i 0x8000000, i 0, i 0, i 0)'
!macroend
