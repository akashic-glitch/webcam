import csv

FILEPATH = "leader/ingester/postal_to_lga.csv"

VALID_OUTPUTS = [
	"Central Coast",
	"Inner West Sydney",
	"North Sydney",
	"South East Sydney",
	"South West Sydney",
	"Western Sydney",
	"Victoria Metro South",
	"Victoria Metro West",
	"Other"
]

NSW_LGA_TO_REGION = { 
	"Sydney": "South East Sydney",
    "Central Coast": "Central Coast",
    "North Sydney": "North Sydney", "Mosman": "North Sydney",
    "Willoughby": "North Sydney", "Lane Cove": "North Sydney",
    "Hunters Hill": "North Sydney", "Ryde": "North Sydney",
    "Ku-ring-gai": "North Sydney", "Hornsby": "North Sydney",
    "Northern Beaches": "North Sydney",
    "Inner West": "Inner West Sydney", "Canada Bay": "Inner West Sydney",
    "Burwood": "Inner West Sydney", "Strathfield": "Inner West Sydney",
    "City of Sydney": "South East Sydney", "Woollahra": "South East Sydney",
    "Waverley": "South East Sydney", "Randwick": "South East Sydney",
    "Bayside": "South East Sydney", "Georges River": "South East Sydney",
    "Sutherland Shire": "South East Sydney",
    "Canterbury-Bankstown": "South West Sydney", "Fairfield": "South West Sydney",
    "Liverpool": "South West Sydney", "Campbelltown": "South West Sydney",
    "Camden": "South West Sydney", "Wollondilly": "South West Sydney",
    "Parramatta": "Western Sydney", "Cumberland": "Western Sydney",
    "Blacktown": "Western Sydney", "The Hills Shire": "Western Sydney",
    "Penrith": "Western Sydney",
}

VIC_LGA_TO_REGION = {
    # Victoria Metro South
    "Bayside": "Victoria Metro South",
    "Boroondara": "Victoria Metro South",
    "Cardinia": "Victoria Metro South",
    "Casey": "Victoria Metro South",
    "Frankston": "Victoria Metro South",
    "Glen Eira": "Victoria Metro South",
    "Greater Dandenong": "Victoria Metro South",
    "Kingston": "Victoria Metro South",
    "Mornington Peninsula": "Victoria Metro South",
    "Port Phillip": "Victoria Metro South",
    "Stonnington": "Victoria Metro South",

    # Victoria Metro West (DELWP/EPA "Western" region)
    "Brimbank": "Victoria Metro West",
    "Hobsons Bay": "Victoria Metro West",
    "Maribyrnong": "Victoria Metro West",
    "Melton": "Victoria Metro West",
    "Moonee Valley": "Victoria Metro West",
    "Wyndham": "Victoria Metro West",

    # Victoria Metro North
    "Banyule": "Victoria Metro North",
    "Darebin": "Victoria Metro North",
    "Hume": "Victoria Metro North",
    "Merri-bek": "Victoria Metro North",
    "Mitchell": "Victoria Metro North",
    "Nillumbik": "Victoria Metro North",
    "Whittlesea": "Victoria Metro North",

    # Victoria Metro East (DELWP/EPA "Eastern" region)
    "Knox": "Victoria Metro East",
    "Manningham": "Victoria Metro East",
    "Maroondah": "Victoria Metro East",
    "Monash": "Victoria Metro East",
    "Whitehorse": "Victoria Metro East",
    "Yarra Ranges": "Victoria Metro East",

    # Victoria Metro Inner
    "Melbourne": "Victoria Metro Inner",
    "Yarra": "Victoria Metro Inner",
}


class RegionMap:
	""" A mapping from postal codes to regions (departments)"""

	def __init__(self):

		self.postal_to_lga = dict() #'postcode' -> 'region:state'

		with open(FILEPATH, newline='', encoding='utf-8') as f:
			reader = csv.DictReader(f)
			for row in reader:
				self.postal_to_lga[row['postcode']] = f"{row['lgaregion']}:{row['state']}"


	def getRegion(self, postcode: str) -> str:
		# join postal_to_lga with lga_to_region
		lga_state = self.postal_to_lga.get(postcode)
		[lga, state] = lga_state.split(":") if lga_state else [None, None]

		if not lga:
			return None

		region = None
		if state == "NSW":
			region = NSW_LGA_TO_REGION.get(lga)
		elif state == "VIC":
			region = VIC_LGA_TO_REGION.get(lga)

		if region in VALID_OUTPUTS:
			return region
		else:
			return "Other"
