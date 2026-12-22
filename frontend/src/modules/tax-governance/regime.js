/* The API sends a seller entity's tax regime as an enum value ("governed", "legacy_manual"); older mocks and screens used the
 * names ("GOVERNED", "LEGACY_MANUAL"). Compare case-insensitively so both work. */
export const regimeIs = (regime, name) => String(regime ?? "").toUpperCase() === name;
