-- Starting list of known places, carried over from the monorepo's geocoder (KEY_PHRASES).
-- These matched anywhere in the location text there, so they are substring patterns here.
-- Add campus lots and buildings, airport codes and corrections the same way.
INSERT INTO known_places (applies_to, pattern, is_substring, lat, lng, place, note) VALUES
    (NULL, 'B8', true, 28.5939606, -81.2014182, 'Lot B8', 'monorepo KEY_PHRASES'),
    (NULL, '36 PINE ST W', true, 28.5412345, -81.3797360, NULL, 'monorepo KEY_PHRASES'),
    (NULL, 'ON CAMPUS', true, 28.6024367, -81.2000568, 'UCF Main Campus', 'monorepo KEY_PHRASES'),
    (NULL, 'PLAZA DR E', true, 28.6069698, -81.1967868, NULL, 'monorepo KEY_PHRASES'),
    (NULL, 'PLAZA DR W', true, 28.6074074, -81.1980356, NULL, 'monorepo KEY_PHRASES'),
    (NULL, 'GEMINI/SCORPIUS', true, 28.6018854, -81.1944728, NULL, 'monorepo KEY_PHRASES'),
    (NULL, 'KINGS KNIGHT', true, 28.6104158, -81.2154757, 'Kings Knight', 'monorepo KEY_PHRASES'),
    (NULL, 'KROSSING', true, 28.6113891, -81.2113697, 'Knights Krossing', 'monorepo KEY_PHRASES'),
    (NULL, '410 TERRY AVE N', true, 28.537944, -81.386917, NULL, 'monorepo KEY_PHRASES')
ON CONFLICT (applies_to, pattern) DO NOTHING;
