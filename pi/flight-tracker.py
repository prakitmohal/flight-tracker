import os, requests, json, time, geopy.distance, argparse, base64, datetime, re, configparser, routes, airlines, aircraft_names
from PIL import Image, ImageDraw, ImageFont, ImageOps
from collections import namedtuple

W, H = 128, 64
LOGO_SIZE = 35
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
LOGO_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "airline-logos")

def font(size):
    try:
        return ImageFont.truetype(FONT, size)
    except OSError:
        return ImageFont.load_default()

def load_logo(flightNum, owner=None):
    code = airlines.logo_code(flightNum, owner).upper()

    try:
        names = sorted(os.listdir(LOGO_DIR))
    except OSError:
        names = []

    matches = [
        name for name in names
        if len(code) == 3 and code.isalpha()
        and os.path.splitext(name)[0].upper() == code
    ]

    for name in matches + ["jet-emoji.png"]:
        try:
            logo = Image.open(os.path.join(LOGO_DIR, name)).convert("RGBA")
        except OSError:
            continue   # not an image, or unreadable: try the next match

        # flatten any transparency onto black
        bg = Image.new("RGBA", logo.size, "black")
        logo = Image.alpha_composite(bg, logo).convert("RGB")

        # scale to fit the logo area, keeping aspect ratio, then center on black
        logo = ImageOps.contain(logo, (LOGO_SIZE, LOGO_SIZE), Image.LANCZOS)
        box = Image.new("RGB", (LOGO_SIZE, LOGO_SIZE), "black")
        box.paste(logo, ((LOGO_SIZE - logo.width) // 2, (LOGO_SIZE - logo.height) // 2))
        return box

    return None

def fit_font(d, text, max_w, start=12, min_size=6):
    # largest font size (up to `start`) at which the text fits max_w pixels
    for size in range(start, min_size - 1, -1):
        f = font(size)
        if d.textlength(text, font=f) <= max_w:
            return f
    return font(min_size)

def fmt_alt(alt):
    # alt_baro can be the string "ground"
    return f"{alt:,} ft" if isinstance(alt, (int, float)) else str(alt)

def fmt_heading(track):
    directions = (
        "N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
        "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW",
    )
    if not isinstance(track, (int, float)):
        return ""
    direction = directions[int((track % 360 + 11.25) // 22.5) % len(directions)]
    return "\u2009".join(direction)

def render(m):
    img = Image.new("RGB", (W, H), "black")
    d = ImageDraw.Draw(img)
    d.fontmode = "1"   # no antialiasing: crisper on an LED matrix

    # Logo: top left, with a 1px white border just outside it
    logo = load_logo(m.flightNum, m.airline)
    if logo:
        d.rectangle((0, 0, LOGO_SIZE + 1, LOGO_SIZE + 1), outline="white")
        img.paste(logo, (1, 1))

    # Lines 1-2: right of the logo
    tx = LOGO_SIZE + 6
    text_w = 126 - tx

    flight = airlines.display_flight(m.flightNum, m.airline)
    d.text((tx, 6), flight,
           font=fit_font(d, flight, text_w), fill="white", anchor="lm")

    alt = fmt_alt(m.altitude)
    heading = fmt_heading(m.track)
    if heading:
        alt += f" {heading}"
    d.text((tx, 19), alt,
           font=fit_font(d, alt, text_w), fill="white", anchor="lm")

    # Lines 3-5: centered across the display
    if m.origin:
        route = f"{m.origin}->{m.destination}"
        d.text((tx, 32), route,
               font=fit_font(d, route, text_w), fill="white", anchor="lm")

    airline = airlines.display_airline(m.flightNum, m.airline)
    if airline:
        d.text((64, 45), airline,
               font=fit_font(d, airline, 124), fill="white", anchor="mm")

    aircraft = aircraft_names.display_name(m.aircraft)
    if aircraft:
        d.text((64, 58), aircraft,
               font=fit_font(d, aircraft, 124), fill="white", anchor="mm")

    return img


def send_frame(img):
    raw = img.convert("RGB").tobytes()   # r,g,b,r,g,b,...
    hexdata = "".join(
        f"{((raw[i] & 0xF8) << 8) | ((raw[i + 1] & 0xFC) << 3) | (raw[i + 2] >> 3):04x}"
        for i in range(0, len(raw), 3)
    )
    requests.post(boardUrl, data=hexdata,
                  headers={"Content-Type": "text/plain"}, timeout=10)

def blank_screen():
    try:
        send_frame(Image.new("RGB", (W, H), "black"))
    except requests.RequestException as e:
        print("Board blank failed:", e)

def play_chime():
    try:
        requests.get(boardUrl.replace("/frame", "/do?c=chime"), timeout=5)
    except requests.RequestException as e:
        print("Chime failed:", e)

# notification sent
def notify(link, message):

    payload = ""

    print(message)

    airline = airlines.display_airline(message.flightNum, message.airline)
    if airline:
        payload += airline + " "

    payload += airlines.display_flight(message.flightNum, message.airline) + "\n"

    aircraft = aircraft_names.display_name(message.aircraft)
    if aircraft:
        payload += aircraft + "\n"

    if message.origin:
        payload += message.origin + "->" + message.destination + "\n"

    payload += "Altitude: " + str(message.altitude) + " ft"

    print(payload)

    # existing notification
    # turn on if you want to notify NTFY
    #try:
    #    requests.post(link, payload, timeout=10)
    #except requests.RequestException as e:
    #    print("Notification failed:", e)

    # play chime and draw it on the LED board
    play_chime()
    
    try:
        send_frame(render(message))
    except requests.RequestException as e:
        print("Board update failed:", e)


# read config file
config = configparser.ConfigParser()
config.read("config.ini")
s = config["settings"]

key = configparser.ConfigParser()
config.read("keys.ini")
k = config["settings"]

feederUrl = "http://" + k["localIp"] + s["feederUrl"]
lat = float(k["lat"])
lon = float(k["lon"])
ntfyUrl = s["ntfyUrl"] + k["ntfyEndpoint"]
boardUrl = s["boardUrl"]

myCoords = (lat,lon)
Plane = namedtuple("Plane",["flightNum","distance","altitude","aircraft","airline","lat","lon","track"])
Message = namedtuple("Message",["flightNum","altitude","airline","aircraft","origin","destination","track"])

# if a plane is within 1.5 nm I can hear it at my place (unless it's at 35k feet)
minDistance = 1.5

parser = argparse.ArgumentParser()
parser.add_argument("--flight", metavar="CALLSIGN",
                    help="look up a callsign in the current ADS-B feed and display it once")
parser.add_argument("--test2", action="store_true", help=argparse.SUPPRESS)
args = parser.parse_args()

# Calling this code just grabs info for the nearest plane each time
if args.test2:
    minDistance = 1000


routes.init()
blank_screen()

if args.flight:
    try:
        response = requests.get(feederUrl, timeout=10)
        response.raise_for_status()
        data = response.json()
    except (requests.RequestException, ValueError) as e:
        print("Could not read aircraft feeder:", e)
        raise SystemExit(1)

    callsign = args.flight.strip().upper()
    if not callsign:
        parser.error("--flight requires a non-empty callsign")

    aircraft_data = next(
        (plane for plane in data.get("aircraft", [])
         if (plane.get("flight") or "").strip().upper() == callsign),
        None,
    )

    if aircraft_data is None:
        print(f"{callsign} was not found in the current ADS-B feed.")
        raise SystemExit(1)
    if any(aircraft_data.get(key) is None for key in ("lat", "lon", "alt_baro")):
        print(f"{callsign} is in the feed but is missing position or altitude data.")
        raise SystemExit(1)

    origin, destination = routes.lookup_route(
        callsign, aircraft_data["lat"], aircraft_data["lon"],
        aircraft_data.get("track"))
    message = Message(
        callsign,
        aircraft_data["alt_baro"],
        aircraft_data.get("ownOp"),
        aircraft_data.get("desc") or aircraft_data.get("t"),
        origin,
        destination,
        aircraft_data.get("track"),
    )
    notify(ntfyUrl, message)
    raise SystemExit(0)

while(1):
   
    # Clear Screen and Data
    os.system('clear')
    flightData = []
    payload = []
    
    # Load data into the program
    data = requests.get(feederUrl).json()

    for x in range(len(data['aircraft'])):

        # only add if if a latitude and altitude are available to pull
        if 'lat' in data['aircraft'][x] and 'alt_baro' in data['aircraft'][x]:
 
            # create a list of flight numbers, distance from myself, and altitude
            flightNum = data['aircraft'][x].get('flight','').strip()

            dataCoords = (data['aircraft'][x]['lat'],data['aircraft'][x]['lon'])
            distance = round(geopy.distance.distance(myCoords,dataCoords).nm,1)

            altitude = data['aircraft'][x]['alt_baro']
            aircraft = data['aircraft'][x].get('desc') or data['aircraft'][x].get('t')
            airline = data['aircraft'][x].get('ownOp')

            flightData.append(Plane(
                flightNum, distance, altitude, aircraft, airline,
                dataCoords[0], dataCoords[1], data['aircraft'][x].get('track')))

    # sort the list by distance
    if len(flightData) >= 1:
        
        flightData.sort(key=lambda p: p.distance)
        
        # print a timestamp to see when it last ran
        print(datetime.datetime.fromtimestamp(data['now']).strftime('%Y-%m-%d %I:%M:%S %p\n'))
        print(flightData[0])

        if flightData[0].distance < minDistance:
           
            flightNum = flightData[0].flightNum
           
            print("\nGathering info on flight",flightNum)
            print()
           
            altitude = flightData[0].altitude
            aircraft = flightData[0].aircraft
            airline = flightData[0].airline
            origin = ""
            destination = ""

            if flightNum:
                origin, destination = routes.lookup_route(
                    flightNum, flightData[0].lat, flightData[0].lon,
                    flightData[0].track)
                                    
            payload.append(Message(
                flightNum, altitude, airline, aircraft, origin, destination,
                flightData[0].track))
            
            notify(ntfyUrl,payload[0])

            # mute notifications so we're not hammered with them for the same flight
            time.sleep(30)
            blank_screen() 
            time.sleep(60)
   
    # poll every 5 seconds 
    time.sleep(5)

