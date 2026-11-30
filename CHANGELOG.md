# Changelog

## 0.9.1

### Nowości
- **Porównanie dwóch ostatnich cięć tej samej płyty** pokazuje proces z G-code, czas druku, zużycie filamentu i najwyższy przepływ p99.
- **Podgląd zmian procesu** pozwala sprawdzić wartości przed zapisem. Zatwierdzenie tworzy osobny preset FF, a przycisk powrotu przywraca poprzednio wybrany proces w bieżącej sesji.
- Raport pokazuje nazwę procesu z G-code i godzinę odczytu pliku.

### Poprawki
- W wydrukach wielomateriałowych kontrola przepływu używa ruchów i średnicy filamentu sprawdzanego ekstrudera.
- Spóźniona analiza starszego G-code nie nadpisuje raportu dla nowszego cięcia.
- Przeliczanie procesu z okna Kontroli zachowuje osobne wartości prędkości i przyspieszeń dla wariantów ekstruderów, jeśli profil drukarki je definiuje.

### English
- Compare the last two slices of the same plate by process, print time, filament usage and highest p99 flow.
- Preview process changes before saving a separate FF preset, and return to the previously selected process during the session.
- See the process from the G-code and when it was read.
- Flow checks use the checked extruder’s moves and filament diameter. Stale reports are discarded, and recalculated process presets preserve per-variant settings.
