\version "2.24.4"
\language "english"

\score {
  \new PianoStaff <<
    \new Staff {
      \clef treble
      \time 4/4
      s4 s4 f'4 a'4 | b'4 f''4 g''4
    }
    \new Staff {
      \clef bass
      \time 4/4
      a,4 a4 s4 s4 | s4 s4 s4
    }
  >>
  \layout { }
}
