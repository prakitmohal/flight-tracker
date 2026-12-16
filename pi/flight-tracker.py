import os, requests, json, time, geopy.distance, sys, base64, datetime, re, configparser
from PIL import Image, ImageDraw, ImageFont
from collections import namedtuple

W, H = 128, 64
FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
LOGO_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "airline-logos")

def font(size):
    try:
        return ImageFont.truetype(FONT_BOLD, size)
    except OSError:
        return ImageFont.load_default()

def load_logo(flightNum):
    # airline code = first 3 letters of the callsign (UAL, DAL...)
    code = flightNum[:3].upper()
    if len(code) != 3 or not code.isalpha():
        return None

    try:
        names = sorted(os.listdir(LOGO_DIR))
    except OSError:
        return None

    for name in names:
        stem, ext = os.path.splitext(name)
        if stem.upper() != code:
            continue
        try:
            logo = Image.open(os.path.join(LOGO_DIR, name)).convert("RGBA")
        except OSError:
            continue   # not an image, or unreadable: try the next match

        # flatten any transparency onto black
        bg = Image.new("RGBA", logo.size, "black")
        logo = Image.alpha_composite(bg, logo).convert("RGB")

        # scale to fit 32x32, keeping aspect ratio, then center on black
        logo = ImageOps.contain(logo, (32, 32), Image.LANCZOS)
        box = Image.new("RGB", (32, 32), "black")
        box.paste(logo, ((32 - logo.width) // 2, (32 - logo.height) // 2))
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

def render(m):
    img = Image.new("RGB", (W, H), "black")
    d = ImageDraw.Draw(img)
    d.fontmode = "1"   # no antialiasing: crisper on an LED matrix

    # Logo: top left, 32x32 with a 1px white border just outside it
    logo = load_logo(m.flightNum)
    if logo:
        d.rectangle((0, 0, 33, 33), outline="white")
        img.paste(logo, (1, 1))

    # Lines 1-2: right of the logo (centers at y=8 and y=24)
    tx = 38
    text_w = 126 - tx
    d.text((tx, 8), m.flightNum,
           font=fit_font(d, m.flightNum, text_w), fill="white", anchor="lm")
    alt = fmt_alt(m.altitude)
    d.text((tx, 24), alt,
           font=fit_font(d, alt, text_w), fill="white", anchor="lm")

    # Line 3: route, centered (y=40)
    if m.origin:
        route = f"{m.origin}->{m.destination}"
        d.text((64, 40), route,
               font=fit_font(d, route, 124), fill="white", anchor="mm")

    # Line 4: aircraft type, centered (y=56)
    if m.aircraft:
        d.text((64, 56), m.aircraft,
               font=fit_font(d, m.aircraft, 124), fill="white", anchor="mm")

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

    if message.airline:
        payload += message.airline + " "

    payload += message.flightNum + "\n"

    if message.aircraft:
        payload += message.aircraft + "\n"

    if message.origin:
        payload += message.origin + "->" + message.destination + "\n"

    payload += "Altitude: " + str(message.altitude) + " ft"

    print(payload)

    # existing notification
    try:
        requests.post(link, payload, timeout=10)
    except requests.RequestException as e:
        print("Notification failed:", e)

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
adsbUrl = s["adsbUrl"]
ntfyUrl = s["ntfyUrl"] + k["ntfyEndpoint"]
boardUrl = s["boardUrl"]

myCoords = (lat,lon)
Plane = namedtuple("Plane",["flightNum","distance","altitude","aircraft","airline"])
Message = namedtuple("Message",["flightNum","altitude","airline","aircraft","origin","destination"])


# calling this code with test puts in a test aircraft
if "--test" in sys.argv:
    i = sys.argv.index("--test")
    callsign = sys.argv[i + 1] if len(sys.argv) > i + 1 else "UAL123"
    m = Message(callsign, 35000, "United", "Boeing 737", "JFK", "LAX")
    notify(ntfyUrl, m)
    
    time.sleep(10)
    blank_screen() 
    
    sys.exit()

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
            aircraft = data['aircraft'][x].get('desc')
            airline = data['aircraft'][x].get('ownOp')

            flightData.append(Plane(flightNum,distance,altitude,aircraft,airline))

    # sort the list by distance
    if len(flightData) >= 1:
        
        flightData.sort(key=lambda p: p.distance)
        
        # print a timestamp to see when it last ran
        print(datetime.datetime.fromtimestamp(data['now']).strftime('%Y-%m-%d %I:%M:%S %p\n'))
        print(flightData[0])

        # if a plane is within 1.5nm we can hear it
        if flightData[0].distance < 1.5:
           
            flightNum = flightData[0].flightNum
           
            print("\nGathering info on flight",flightNum)
            print()
           
            altitude = flightData[0].altitude
            aircraft = flightData[0].aircraft
            airline = flightData[0].airline
            origin = ""
            destination = ""

            # hit the API to gather some more info. Only do it if there's a flightnumber
            if (False):
            #flightNum:
            
                apiCall = {"planes": [{"callsign": flightNum}]}
                response = requests.post(adsbUrl,json=apiCall)
                data = response.json()

                print(json.dumps(data, indent=4))

                if data[0].get('_airports'):
                    origin = data[0]['_airports'][0]['iata']
                    destination = data[0]['_airports'][1]['iata']

            payload.append(Message(flightNum,altitude,airline,aircraft,origin,destination))
            notify(ntfyUrl,payload[0])

            # mute notifications so we're not hammered with them
            time.sleep(10)
            blank_screen() 
            time.sleep(90)
   
    # poll every 5 seconds 
    time.sleep(5)

