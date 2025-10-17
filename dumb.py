import requests
from bs4 import BeautifulSoup
import pandas as pd
import json
import random
from datetime import datetime, timedelta
import warnings
warnings.filterwarnings('ignore')

class CochinPortDataExtractor:
    def __init__(self):
        self.ships_url = "https://www.cochinport.gov.in/shipsinport"
        self.berth_url = "https://www.cochinport.gov.in/berth-information"
        self.synthetic_notes = []
        
    def fetch_data(self, url):
        """Fetch and parse the webpage"""
        try:
            response = requests.get(url, verify=False)
            soup = BeautifulSoup(response.content, 'html.parser')
            tables = soup.find_all('table')
            return tables
        except Exception as e:
            print(f"Error fetching data from {url}: {e}")
            return []
    
    def extract_tables_data(self, tables):
        """Extract data from all tables and structure it"""
        table_data = []
        
        for i, table in enumerate(tables):
            data = []
            headers = []
            
            # Extract headers
            header_row = table.find('tr')
            if header_row:
                headers = [th.get_text(strip=True) for th in header_row.find_all(['th', 'td'])]
            
            # Extract rows
            for row in table.find_all('tr')[1:]:
                cells = [cell.get_text(strip=True) for cell in row.find_all(['td', 'th'])]
                if cells and any(cell.strip() for cell in cells):
                    data.append(cells)
            
            table_data.append({
                'table_number': i + 1,
                'headers': headers,
                'data': data
            })
        
        return table_data
    
    def extract_real_berth_data(self):
        """Extract real berth data from Cochin Port berth information page"""
        print("Fetching real berth data from Cochin Port...")
        tables = self.fetch_data(self.berth_url)
        
        berths = []
        
        if not tables:
            print("Warning: Could not fetch berth data. Falling back to synthetic data.")
            return None
        
        # Process berth information table
        for table in tables:
            # Extract headers
            header_row = table.find('tr')
            if not header_row:
                continue
                
            headers = [th.get_text(strip=True) for th in header_row.find_all(['th', 'td'])]
            
            # Check if this is the berth information table
            if 'BERTH / MOORING' in headers or 'BERTH' in str(headers).upper():
                # Find column indices
                berth_name_idx = -1
                max_length_idx = -1
                max_draft_idx = -1
                products_idx = -1
                
                for idx, header in enumerate(headers):
                    header_upper = header.upper()
                    if 'BERTH' in header_upper or 'MOORING' in header_upper:
                        berth_name_idx = idx
                    elif 'LENGTH' in header_upper:
                        max_length_idx = idx
                    elif 'DRAFT' in header_upper:
                        max_draft_idx = idx
                    elif 'PRODUCT' in header_upper or 'HANDLED' in header_upper:
                        products_idx = idx
                
                # Extract rows
                for row in table.find_all('tr')[1:]:
                    cells = [cell.get_text(strip=True) for cell in row.find_all(['td', 'th'])]
                    
                    if not cells or len(cells) < 3:
                        continue
                    
                    # Extract berth information
                    berth_name = cells[berth_name_idx] if berth_name_idx != -1 and berth_name_idx < len(cells) else ""
                    max_length = cells[max_length_idx] if max_length_idx != -1 and max_length_idx < len(cells) else ""
                    max_draft = cells[max_draft_idx] if max_draft_idx != -1 and max_draft_idx < len(cells) else ""
                    products = cells[products_idx] if products_idx != -1 and products_idx < len(cells) else ""
                    
                    if not berth_name.strip():
                        continue
                    
                    # Parse numeric values
                    try:
                        berth_length = float(max_length) if max_length else None
                    except:
                        berth_length = None
                    
                    try:
                        berth_depth = float(max_draft) if max_draft else None
                    except:
                        berth_depth = None
                    
                    # Determine berth specialization from products
                    specialization = self.determine_specialization(products)
                    
                    # Generate synthetic data only for missing fields
                    exposure = random.choice(["HIGH", "MEDIUM", "LOW"])
                    shore_power = random.choice([True, False])
                    
                    berth_data = {
                        "Berth_Name": berth_name,
                        "Berth_Specialization": specialization if specialization else products,
                        "Berth_Length": berth_length,
                        "Berth_Depth_LowTide": berth_depth,
                        "Berth_Exposure": exposure,
                        "Shore_Power_Available": shore_power,
                        "Products_Handled": products
                    }
                    berths.append(berth_data)
        
        # Note which fields are synthetic
        if berths:
            self.synthetic_notes.extend([
                "Berth_Exposure: Synthetic (random assignment)",
                "Shore_Power_Available: Synthetic (random assignment)"
            ])
        
        return berths if berths else None
    
    def determine_specialization(self, products):
        """Determine berth specialization from products handled"""
        if not products:
            return "General Cargo"
        
        products_lower = products.lower()
        
        if any(word in products_lower for word in ['container', 'teu']):
            return "Container"
        elif any(word in products_lower for word in ['oil', 'crude', 'petroleum', 'lpg', 'lng', 'chemical']):
            return "Tanker"
        elif any(word in products_lower for word in ['coal', 'ore', 'bulk', 'grain', 'fertilizer']):
            return "Dry Bulk"
        elif any(word in products_lower for word in ['ro-ro', 'vehicle', 'car']):
            return "RoRo"
        else:
            return "General Cargo"
    
    def generate_synthetic_berth_data(self, berth_name):
        """Generate synthetic berth data for missing fields (fallback only)"""
        berth_specializations = {
            "OB-1": "Dry Bulk/Coal",
            "OB-2": "Container",
            "OB-3": "General Cargo", 
            "OB-4": "Tanker",
            "OB-5": "Container",
            "OB-6": "Dry Bulk",
            "Q1": "Container",
            "Q2": "General Cargo",
            "Q3": "Tanker",
            "Q4": "Dry Bulk"
        }
        
        specialization = berth_specializations.get(berth_name, "General Cargo")
        
        # Generate realistic dimensions based on specialization
        if "Container" in specialization:
            length = random.uniform(250, 400)
            depth = random.uniform(14, 18)
        elif "Tanker" in specialization:
            length = random.uniform(300, 450)
            depth = random.uniform(16, 22)
        elif "Bulk" in specialization:
            length = random.uniform(200, 350)
            depth = random.uniform(12, 16)
        else:
            length = random.uniform(150, 250)
            depth = random.uniform(10, 14)
        
        exposure = random.choice(["HIGH", "MEDIUM", "LOW"])
        shore_power = random.choice([True, False])
        
        return {
            "Berth_Specialization": specialization,
            "Berth_Length": round(length, 1),
            "Berth_Depth_LowTide": round(depth, 1),
            "Berth_Exposure": exposure,
            "Shore_Power_Available": shore_power
        }
    
    def generate_synthetic_vessel_data(self, vessel_name, cargo_info):
        """Generate synthetic vessel data for missing fields"""
        # Map cargo to vessel type
        cargo_lower = cargo_info.lower() if cargo_info else ""
        if any(word in cargo_lower for word in ['container', 'teu']):
            vessel_type = "Container Ship"
            length = random.uniform(200, 400)
            draft = random.uniform(10, 16)
        elif any(word in cargo_lower for word in ['bulk', 'coal', 'ore', 'grain']):
            vessel_type = "Bulk Carrier"
            length = random.uniform(150, 300)
            draft = random.uniform(8, 14)
        elif any(word in cargo_lower for word in ['oil', 'crude', 'petrol', 'chemical']):
            vessel_type = "Tanker"
            length = random.uniform(250, 350)
            draft = random.uniform(12, 20)
        else:
            vessel_type = "General Cargo"
            length = random.uniform(100, 200)
            draft = random.uniform(6, 12)
        
        # Generate priority based on cargo type
        priority_options = ["High", "Medium", "Low"]
        if any(word in cargo_lower for word in ['oil', 'chemical', 'dangerous']):
            priority = "High"
        elif any(word in cargo_lower for word in ['container', 'perishable']):
            priority = "Medium"
        else:
            priority = "Low"
        
        return {
            "vessel_type": vessel_type,
            "vessel_length": round(length, 1),
            "vessel_draft": round(draft, 1),
            "priority_level": priority
        }
    
    def generate_resource_constraints(self, table_data):
        """Generate synthetic resource constraints based on cargo data"""
        # Count active vessels from table data to estimate resource needs
        active_vessels = 0
        total_cargo = 0
        
        for table in table_data:
            if 'VESSEL' in str(table['headers']) or 'Vessel' in str(table['headers']):
                active_vessels = max(active_vessels, len(table['data']))
            
            if 'CARGO' in str(table['headers']) or 'Cargo' in str(table['headers']):
                for row in table['data']:
                    if len(row) > 3:  # Assuming cargo quantity is available
                        try:
                            cargo_qty = float(str(row[4]).split()[0]) if len(row) > 4 else 0
                            total_cargo += cargo_qty
                        except:
                            pass
        
        # Generate resource constraints based on activity level
        base_pilots = 50
        base_tugs = 30
        base_cranes = 40
        base_labor = 100
        
        # Adjust based on vessel count and cargo
        pilot_factor = min(1.0, active_vessels / 20)
        tug_factor = min(1.0, active_vessels / 15)
        crane_factor = min(1.0, total_cargo / 50000)
        labor_factor = min(1.0, total_cargo / 100000)
        
        return {
            "pilots": int(base_pilots * (1 - pilot_factor)),
            "tugs": int(base_tugs * (1 - tug_factor)),
            "cranes": int(base_cranes * (1 - crane_factor)),
            "labor": int(base_labor * (1 - labor_factor))
        }
    
    def parse_date_time(self, date_str, time_str=""):
        """Parse date and time strings into proper format"""
        try:
            # Handle various date formats
            if date_str:
                # Simple date parsing (you might need to adjust based on actual format)
                if '/' in date_str:
                    day, month, year = date_str.split('/')
                    date_obj = datetime(int(year), int(month), int(day))
                else:
                    # Assume DD.MM.YYYY format
                    day, month, year = date_str.split('.')
                    date_obj = datetime(int(year), int(month), int(day))
                
                # Add random time if not provided
                if time_str:
                    try:
                        hours, minutes = map(int, time_str.split(':'))
                        date_obj = date_obj.replace(hour=hours, minute=minutes)
                    except:
                        date_obj = date_obj.replace(hour=random.randint(8, 18))
                else:
                    date_obj = date_obj.replace(hour=random.randint(8, 18))
                
                return date_obj.strftime("%Y-%m-%d %H:%M:%S")
        except:
            pass
        
        # Return a realistic future date if parsing fails
        future_date = datetime.now() + timedelta(days=random.randint(1, 7))
        return future_date.strftime("%Y-%m-%d %H:%M:%S")
    
    def extract_vessels_data(self, table_data):
        """Extract and enhance vessels data"""
        vessels = []
        vessel_counter = 1
        
        for table in table_data:
            headers = table['headers']
            data = table['data']
            
            if not headers or not data:
                continue
            
            # Table 1: Main ships in port table
            if 'VESSEL' in str(headers) and 'CARGO' in str(headers):
                vessel_index = headers.index('VESSEL') if 'VESSEL' in headers else -1
                eta_index = headers.index('ATA/ ETA') if 'ATA/ ETA' in headers else -1
                cargo_index = headers.index('CARGO') if 'CARGO' in headers else -1
                agent_index = headers.index('AGENT') if 'AGENT' in headers else -1
                
                for row in data:
                    if vessel_index < len(row) and row[vessel_index].strip():
                        vessel_name = row[vessel_index].strip()
                        eta = row[eta_index] if eta_index < len(row) else ""
                        cargo = row[cargo_index] if cargo_index < len(row) else ""
                        agent = row[agent_index] if agent_index < len(row) else ""
                        
                        # Generate synthetic data for missing fields
                        synthetic_data = self.generate_synthetic_vessel_data(vessel_name, cargo)
                        
                        vessel_data = {
                            "vessel_id": f"V{vessel_counter:03d}",
                            "vessel_name": vessel_name,
                            "vessel_type": synthetic_data["vessel_type"],
                            "vessel_length": synthetic_data["vessel_length"],
                            "vessel_draft": synthetic_data["vessel_draft"],
                            "eta": self.parse_date_time(eta.split()[0] if eta else "", ""),
                            "priority_level": synthetic_data["priority_level"],
                            "cargo_info": cargo,
                            "agent": agent
                        }
                        vessels.append(vessel_data)
                        vessel_counter += 1
        
        # Note synthetic fields
        self.synthetic_notes.extend([
            "vessel_type: Synthetic (inferred from cargo type)",
            "vessel_length: Synthetic (random based on vessel type)",
            "vessel_draft: Synthetic (random based on vessel type)", 
            "priority_level: Synthetic (assigned based on cargo type)",
            "eta: Partially synthetic (time component added)"
        ])
        
        return vessels
    
    def extract_berths_data(self, table_data):
        """Extract berths data - prioritize real data from berth information page"""
        # First, try to get real berth data
        real_berths = self.extract_real_berth_data()
        
        if real_berths:
            print(f"Successfully extracted {len(real_berths)} berths with real data")
            return real_berths
        
        # Fallback to extracting from ships in port page with synthetic enhancement
        print("Using fallback method to extract berth data from ships in port page...")
        berths = []
        used_berths = set()
        
        for table in table_data:
            headers = table['headers']
            data = table['data']
            
            if not headers or not data:
                continue
            
            # Table 2: Berth allotment table
            if 'Berth Allotted' in str(headers):
                berth_index = headers.index('Berth Allotted') if 'Berth Allotted' in headers else -1
                
                for row in data:
                    if berth_index < len(row) and row[berth_index].strip():
                        berth_name = row[berth_index].strip()
                        if berth_name not in used_berths:
                            synthetic_data = self.generate_synthetic_berth_data(berth_name)
                            
                            berth_data = {
                                "Berth_Name": berth_name,
                                "Berth_Specialization": synthetic_data["Berth_Specialization"],
                                "Berth_Length": synthetic_data["Berth_Length"],
                                "Berth_Depth_LowTide": synthetic_data["Berth_Depth_LowTide"],
                                "Berth_Exposure": synthetic_data["Berth_Exposure"],
                                "Shore_Power_Available": synthetic_data["Shore_Power_Available"]
                            }
                            berths.append(berth_data)
                            used_berths.add(berth_name)
            
            # Table 3: Berth operations table
            if 'Berth' in str(headers) and 'Vessel' in str(headers):
                berth_index = headers.index('Berth') if 'Berth' in headers else -1
                
                for row in data:
                    if berth_index < len(row) and row[berth_index].strip():
                        berth_name = row[berth_index].strip()
                        if berth_name not in used_berths:
                            synthetic_data = self.generate_synthetic_berth_data(berth_name)
                            
                            berth_data = {
                                "Berth_Name": berth_name,
                                "Berth_Specialization": synthetic_data["Berth_Specialization"],
                                "Berth_Length": synthetic_data["Berth_Length"],
                                "Berth_Depth_LowTide": synthetic_data["Berth_Depth_LowTide"],
                                "Berth_Exposure": synthetic_data["Berth_Exposure"],
                                "Shore_Power_Available": synthetic_data["Shore_Power_Available"]
                            }
                            berths.append(berth_data)
                            used_berths.add(berth_name)
        
        # Note synthetic fields
        self.synthetic_notes.extend([
            "Berth_Specialization: Synthetic (mapped from berth name patterns)",
            "Berth_Length: Synthetic (random based on specialization)",
            "Berth_Depth_LowTide: Synthetic (random based on specialization)",
            "Berth_Exposure: Synthetic (random assignment)",
            "Shore_Power_Available: Synthetic (random assignment)"
        ])
        
        return berths
    
    def get_manual_berthing_plan(self):
        """
        Extract current berthing plan from ships in port page and return in scheduling format
        """
        print("Fetching manual berthing plan from Cochin Port...")
        tables = self.fetch_data(self.ships_url)
        
        if not tables:
            print("No tables found.")
            return None
        
        table_data = self.extract_tables_data(tables)
        
        # Extract berth assignments from the current port data
        assigned_vessels = []
        berth_usage = {}
        vessel_counter = 1
        
        for table in table_data:
            headers = table['headers']
            data = table['data']
            
            if not headers or not data:
                continue
            
            # Look for tables with vessel and berth information
            if any(keyword in str(headers).upper() for keyword in ['VESSEL', 'BERTH', 'CARGO']):
                # Find column indices
                vessel_idx = -1
                berth_idx = -1
                cargo_idx = -1
                agent_idx = -1
                eta_idx = -1
                
                for idx, header in enumerate(headers):
                    header_upper = header.upper()
                    if 'VESSEL' in header_upper and 'NAME' not in header_upper:
                        vessel_idx = idx
                    elif 'BERTH' in header_upper:
                        berth_idx = idx
                    elif 'CARGO' in header_upper:
                        cargo_idx = idx
                    elif 'AGENT' in header_upper:
                        agent_idx = idx
                    elif 'ETA' in header_upper or 'ATA' in header_upper:
                        eta_idx = idx
                
                # Extract vessel assignments
                for row in data:
                    if vessel_idx >= 0 and vessel_idx < len(row) and row[vessel_idx].strip():
                        vessel_name = row[vessel_idx].strip()
                        berth_name = row[berth_idx].strip() if berth_idx >= 0 and berth_idx < len(row) else "Unassigned"
                        cargo = row[cargo_idx].strip() if cargo_idx >= 0 and cargo_idx < len(row) else "N/A"
                        agent = row[agent_idx].strip() if agent_idx >= 0 and agent_idx < len(row) else "N/A"
                        eta = row[eta_idx].strip() if eta_idx >= 0 and eta_idx < len(row) else ""
                        
                        # Generate synthetic vessel data
                        synthetic_vessel = self.generate_synthetic_vessel_data(vessel_name, cargo)
                        
                        # Get berth data
                        berth_data = self.get_berth_info(berth_name)
                        
                        # Parse ETA
                        parsed_eta = self.parse_date_time(eta.split()[0] if eta else "", "")
                        berthing_time = parsed_eta
                        
                        # Estimate service time based on vessel type
                        service_hours = 16
                        if synthetic_vessel['vessel_type'] == "Container Ship":
                            service_hours = 12
                        elif synthetic_vessel['vessel_type'] == "Tanker":
                            service_hours = random.choice([32, 36])
                        
                        # Calculate departure time
                        departure_time = (datetime.strptime(berthing_time, "%Y-%m-%d %H:%M:%S") + 
                                        timedelta(hours=service_hours)).strftime("%Y-%m-%d %H:%M:%S")
                        
                        vessel_entry = {
                            "vessel_id": f"V{vessel_counter:03d}",
                            "vessel_name": vessel_name,
                            "vessel_type": synthetic_vessel['vessel_type'],
                            "vessel_length": synthetic_vessel['vessel_length'],
                            "vessel_draft": synthetic_vessel['vessel_draft'],
                            "vessel_beam": 0.0,
                            "gross_tonnage": 0.0,
                            "imo_number": "N/A",
                            "shipping_line": "N/A",
                            "agent_name": agent,
                            "eta": parsed_eta,
                            "priority_level": synthetic_vessel['priority_level'],
                            "cargo_type": cargo,
                            "cargo_volume": 0.0,
                            "number_of_containers": 0,
                            "hazardous_cargo": False,
                            "assigned_berth": berth_name,
                            "berth_specialization": berth_data.get('Berth_Specialization', 'General Cargo'),
                            "berth_length": berth_data.get('Berth_Length', 0.0),
                            "berth_depth": berth_data.get('Berth_Depth_LowTide', 0.0),
                            "berth_exposure": berth_data.get('Berth_Exposure', 'MEDIUM'),
                            "shore_power_available": berth_data.get('Shore_Power_Available', False),
                            "berthing_time": berthing_time,
                            "departure_time": departure_time,
                            "service_time_hours": service_hours,
                            "waiting_time_hours": 0.0
                        }
                        
                        assigned_vessels.append(vessel_entry)
                        
                        # Track berth usage
                        if berth_name not in berth_usage:
                            berth_usage[berth_name] = 0
                        berth_usage[berth_name] += service_hours
                        
                        vessel_counter += 1
        
        # Calculate berth utilization (assuming 7-day planning horizon)
        total_hours = 7 * 24  # 168 hours
        berth_utilization = []
        for berth_name, occupied_hours in sorted(berth_usage.items(), key=lambda x: x[1], reverse=True):
            berth_utilization.append({
                "berth_name": berth_name,
                "occupied_hours": occupied_hours,
                "utilization_percent": round((occupied_hours / total_hours) * 100, 2)
            })
        
        # Calculate vessel type distribution
        vessel_type_dist = {}
        for vessel in assigned_vessels:
            vtype = vessel['vessel_type']
            vessel_type_dist[vtype] = vessel_type_dist.get(vtype, 0) + 1
        
        # Calculate summary statistics
        total_vessels = len(assigned_vessels)
        total_service_time = sum(v['service_time_hours'] for v in assigned_vessels)
        total_waiting_time = sum(v['waiting_time_hours'] for v in assigned_vessels)
        avg_waiting_time = total_waiting_time / total_vessels if total_vessels > 0 else 0
        
        # Get planning horizon
        if assigned_vessels:
            start_date = min(v['berthing_time'] for v in assigned_vessels)
            end_date = max(v['departure_time'] for v in assigned_vessels)
        else:
            start_date = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            end_date = (datetime.now() + timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")
        
        manual_plan = {
            "status": "SUCCESS",
            "optimization_timestamp": datetime.now().isoformat(),
            "planning_horizon": {
                "start_date": start_date,
                "end_date": end_date,
                "duration_days": 7
            },
            "assigned_vessels": assigned_vessels,
            "unassigned_vessels": [],
            "berth_utilization": berth_utilization,
            "vessel_type_distribution": vessel_type_dist,
            "summary": {
                "total_vessels": total_vessels,
                "assigned_vessels": total_vessels,
                "unassigned_vessels": 0,
                "service_rate_percent": 100.0,
                "total_service_time_hours": total_service_time,
                "total_waiting_time_hours": total_waiting_time,
                "average_waiting_time_hours": round(avg_waiting_time, 2)
            }
        }
        
        return manual_plan
    
    def get_berth_info(self, berth_name):
        """Get berth information for a specific berth"""
        # Try to get real berth data
        real_berths = self.extract_real_berth_data()
        
        if real_berths:
            for berth in real_berths:
                if berth['Berth_Name'] == berth_name:
                    return berth
        
        # Fallback to synthetic data
        synthetic_data = self.generate_synthetic_berth_data(berth_name)
        return {
            "Berth_Name": berth_name,
            "Berth_Specialization": synthetic_data["Berth_Specialization"],
            "Berth_Length": synthetic_data["Berth_Length"],
            "Berth_Depth_LowTide": synthetic_data["Berth_Depth_LowTide"],
            "Berth_Exposure": synthetic_data["Berth_Exposure"],
            "Shore_Power_Available": synthetic_data["Shore_Power_Available"]
        }
    
    def generate_final_json(self):
        """Main method to generate the final JSON output"""
        print("Fetching data from Cochin Port ships in port page...")
        tables = self.fetch_data(self.ships_url)
        
        if not tables:
            print("No tables found. Using synthetic data only.")
            return None
        
        print("Extracting table data...")
        table_data = self.extract_tables_data(tables)
        
        print("Processing vessels data...")
        vessels = self.extract_vessels_data(table_data)
        
        print("Processing berths data (prioritizing real data)...")
        berths = self.extract_berths_data(table_data)
        
        print("Generating resource constraints...")
        resource_constraints = self.generate_resource_constraints(table_data)
        
        # Note synthetic resource fields
        self.synthetic_notes.extend([
            "resource_constraints: Synthetic (estimated based on vessel activity and cargo volume)"
        ])
        
        final_data = {
            "vessels": vessels,
            "berths": berths,
            "resource_constraints": resource_constraints,
            "planning_days": 7,
            "data_source": "Cochin Port Authority - Ships in Port & Berth Information",
            "extraction_timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "synthetic_data_notes": list(set(self.synthetic_notes))  # Remove duplicates
        }
        
        return final_data


# Example usage
if __name__ == "__main__":
    extractor = CochinPortDataExtractor()
    
    # Option 1: Get raw data for optimization input
    print("="*60)
    print("OPTION 1: Extracting raw data for optimization")
    print("="*60)
    data = extractor.generate_final_json()
    
    if data:
        # Save to JSON file
        with open('cochin_port_data.json', 'w') as f:
            json.dump(data, f, indent=2)
        
        print("\nRaw data extraction completed!")
        print(f"Total vessels: {len(data['vessels'])}")
        print(f"Total berths: {len(data['berths'])}")
        print("\nSynthetic data notes:")
        for note in data['synthetic_data_notes']:
            print(f"  - {note}")
    
    # Option 2: Get manual berthing plan (current assignments)
    print("\n" + "="*60)
    print("OPTION 2: Extracting manual berthing plan")
    print("="*60)
    manual_plan = extractor.get_manual_berthing_plan()
    
    if manual_plan:
        # Save manual plan to JSON file
        with open('manual_berthing_plan.json', 'w') as f:
            json.dump(manual_plan, f, indent=2)
        
        print("\nManual berthing plan extraction completed!")
        print(f"Status: {manual_plan['status']}")
        print(f"Total vessels assigned: {manual_plan['summary']['assigned_vessels']}")
        print(f"Total service time: {manual_plan['summary']['total_service_time_hours']} hours")
        print(f"Average waiting time: {manual_plan['summary']['average_waiting_time_hours']} hours")
        print(f"\nVessel type distribution:")
        for vtype, count in manual_plan['vessel_type_distribution'].items():
            print(f"  - {vtype}: {count}")
        print(f"\nTop 5 berth utilization:")
        for berth in manual_plan['berth_utilization'][:5]:
            print(f"  - {berth['berth_name']}: {berth['utilization_percent']}% ({berth['occupied_hours']} hours)")