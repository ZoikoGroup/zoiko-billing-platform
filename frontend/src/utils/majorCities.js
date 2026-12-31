// Major cities by state, for suggestions on the sign-up form (item 375). A help list, not a check: any town can be typed.
// The state names are the ones in registrationRegions.js.
const split = (lists) => Object.fromEntries(Object.entries(lists).map(([state, text]) => [state, text.split(", ")]));
const CITIES = {
  "United Kingdom": split({
    England: "London, Birmingham, Manchester, Leeds, Liverpool, Sheffield, Bristol, Newcastle upon Tyne, Nottingham, Leicester, Coventry, Bradford, Southampton, Portsmouth, Brighton, Plymouth, Derby, Wolverhampton, Stoke-on-Trent, Hull, Sunderland, Reading, Milton Keynes, Northampton, Norwich, Oxford, Cambridge, York, Exeter, Bath, Luton, Bournemouth, Swindon, Peterborough, Ipswich, Gloucester, Preston, Slough",
    Scotland: "Glasgow, Edinburgh, Aberdeen, Dundee, Inverness, Perth, Stirling, Paisley, East Kilbride, Livingston, Dunfermline, Ayr",
    Wales: "Cardiff, Swansea, Newport, Wrexham, Barry, Bridgend, Llandudno, Bangor, Aberystwyth, St Davids",
    "Northern Ireland": "Belfast, Derry, Lisburn, Newry, Bangor, Craigavon, Ballymena, Newtownabbey, Omagh, Armagh",
  }),
  Australia: split({
    "New South Wales": "Sydney, Newcastle, Wollongong, Central Coast, Parramatta, Coffs Harbour, Wagga Wagga, Albury, Port Macquarie, Tamworth, Orange, Dubbo",
    Victoria: "Melbourne, Geelong, Ballarat, Bendigo, Shepparton, Mildura, Warrnambool, Wodonga, Traralgon",
    Queensland: "Brisbane, Gold Coast, Sunshine Coast, Townsville, Cairns, Toowoomba, Mackay, Rockhampton, Bundaberg, Hervey Bay, Gladstone",
    "Western Australia": "Perth, Fremantle, Mandurah, Bunbury, Geraldton, Kalgoorlie, Albany, Broome, Karratha",
    "South Australia": "Adelaide, Mount Gambier, Whyalla, Murray Bridge, Port Augusta, Port Pirie, Port Lincoln",
    Tasmania: "Hobart, Launceston, Devonport, Burnie",
    "Australian Capital Territory": "Canberra",
    "Northern Territory": "Darwin, Alice Springs, Palmerston, Katherine",
  }),
  India: split({
    "Andhra Pradesh": "Visakhapatnam, Vijayawada, Guntur, Tirupati, Nellore, Kurnool, Rajahmundry, Kakinada, Anantapur",
    "Arunachal Pradesh": "Itanagar, Naharlagun, Tawang",
    Assam: "Guwahati, Silchar, Dibrugarh, Jorhat, Tezpur",
    Bihar: "Patna, Gaya, Bhagalpur, Muzaffarpur, Darbhanga",
    Chhattisgarh: "Raipur, Bhilai, Bilaspur, Korba, Durg",
    Delhi: "New Delhi, Delhi, Dwarka, Rohini",
    Goa: "Panaji, Margao, Vasco da Gama, Mapusa",
    Gujarat: "Ahmedabad, Surat, Vadodara, Rajkot, Gandhinagar, Bhavnagar, Jamnagar, Vapi, Anand",
    Haryana: "Gurugram, Faridabad, Panipat, Ambala, Hisar, Karnal, Sonipat, Rohtak",
    "Himachal Pradesh": "Shimla, Dharamshala, Solan, Mandi, Baddi",
    Jharkhand: "Ranchi, Jamshedpur, Dhanbad, Bokaro",
    Karnataka: "Bengaluru, Mysuru, Mangaluru, Hubballi, Belagavi, Davanagere, Ballari, Udupi",
    Kerala: "Kochi, Thiruvananthapuram, Kozhikode, Thrissur, Kollam, Kannur, Kottayam, Palakkad",
    "Madhya Pradesh": "Indore, Bhopal, Jabalpur, Gwalior, Ujjain, Sagar",
    Maharashtra: "Mumbai, Pune, Nagpur, Nashik, Thane, Navi Mumbai, Chhatrapati Sambhajinagar, Solapur, Kolhapur, Amravati",
    Manipur: "Imphal",
    Meghalaya: "Shillong, Tura",
    Mizoram: "Aizawl, Lunglei",
    Nagaland: "Kohima, Dimapur",
    Odisha: "Bhubaneswar, Cuttack, Rourkela, Puri, Sambalpur, Berhampur",
    Punjab: "Ludhiana, Amritsar, Jalandhar, Patiala, Mohali, Bathinda",
    Rajasthan: "Jaipur, Jodhpur, Udaipur, Kota, Ajmer, Bikaner, Alwar, Bhilwara",
    Sikkim: "Gangtok",
    "Tamil Nadu": "Chennai, Coimbatore, Madurai, Tiruchirappalli, Salem, Tiruppur, Erode, Vellore, Tirunelveli, Hosur",
    Telangana: "Hyderabad, Warangal, Secunderabad, Nizamabad, Karimnagar, Khammam",
    Tripura: "Agartala",
    "Uttar Pradesh": "Lucknow, Kanpur, Noida, Ghaziabad, Agra, Varanasi, Prayagraj, Meerut, Greater Noida, Bareilly, Aligarh, Moradabad, Gorakhpur",
    Uttarakhand: "Dehradun, Haridwar, Rishikesh, Roorkee, Haldwani, Rudrapur",
    "West Bengal": "Kolkata, Howrah, Siliguri, Durgapur, Asansol, Kharagpur",
    "Andaman and Nicobar Islands": "Port Blair",
    Chandigarh: "Chandigarh",
    "Dadra and Nagar Haveli and Daman and Diu": "Daman, Silvassa, Diu",
    "Jammu and Kashmir": "Srinagar, Jammu, Anantnag, Baramulla",
    Ladakh: "Leh, Kargil",
    Lakshadweep: "Kavaratti",
    Puducherry: "Puducherry, Karaikal",
  }),
};
/** The country's cities for the state, or all of them while no state is chosen. [] where we have no list. */
export function citiesFor(country, state) {
  const byState = CITIES[country];
  if (!byState) return [];
  return state ? byState[state] || [] : [...new Set(Object.values(byState).flat())].sort((a, b) => a.localeCompare(b));
}
