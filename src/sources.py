"""What differs between the three sources: where their locations come from and where they may land."""

from dataclasses import dataclass

# Orange County plus about 25 km on every side.
CENTRAL_FLORIDA = (28.08, -81.91, 29.05, -80.61)
# UCF also has the Daytona and Cocoa campuses, so its box reaches further north and east.
UCF_AREA = (28.00, -81.95, 29.30, -80.55)


# UCF campuses in the Orlando area. A corrected spelling only counts if it lands near one of these.
UCF_ORLANDO_CAMPUSES = (
    (28.6024, -81.2001),  # main campus
    (28.5880, -81.1990),  # Research Park
    (28.5478, -81.3870),  # UCF Downtown
    (28.3675, -81.2795),  # Health Sciences / College of Medicine, Lake Nona
    (28.4296, -81.4410),  # Rosen College
)
# Every UCF campus, so a street name used in several places resolves to the copy near a campus.
# Daytona and Cocoa only help choose between same-named streets: a typo read near Cocoa
# (WEST PLAZA BLVD as Plaza Pkwy W) is far more likely a Main Campus street misspelt.
UCF_CAMPUSES = UCF_ORLANDO_CAMPUSES + (
    (29.1902, -81.0480),  # UCF Daytona Beach (Daytona State College)
    (28.3866, -80.7586),  # UCF Cocoa (Eastern Florida State College)
)


@dataclass(frozen=True)
class Source:
    name: str
    raw_table: str      # where the importer stores records
    raw_column: str     # the location column in that table
    table: str          # where the geocoder writes one row per distinct location
    bounds: tuple[float, float, float, float]
    anchors: tuple[tuple[float, float], ...] = ()
    street_radius_m: float | None = None  # see Resolver
    near_m: float | None = None           # see Resolver: accept a corrected spelling that lands this close to...
    near_anchors: tuple[tuple[float, float], ...] = ()  # ...one of these (default: anchors)


SOURCES = {
    "ucf": Source("ucf", "crimes", "address", "ucf_locations", UCF_AREA, UCF_CAMPUSES, 3000, 5000,
                  UCF_ORLANDO_CAMPUSES),
    "orlando": Source("orlando", "orlando_crimes", "location", "orlando_locations", CENTRAL_FLORIDA),
    "orange": Source("orange", "orange_crimes", "location", "orange_locations", CENTRAL_FLORIDA),
}
