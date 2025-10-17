"""
Flask API for Port Berth Allocation Optimizer
"""

from flask import Flask, request, jsonify
import pandas as pd
import numpy as np
import json
import pickle
import traceback
from datetime import datetime, timedelta
from pulp import LpProblem, LpMinimize, LpVariable, LpBinary, lpSum, PULP_CBC_CMD, LpStatus
import coachinShipExtractor


app = Flask(__name__)

# =============================================================================
# 1. CONFIGURATION
# =============================================================================

MODEL_DIR = 'models/'

# =============================================================================
# 2. VESSEL COMPATIBILITY LOGIC
# =============================================================================

def get_compatible_berth_types(vessel_type):
    """Get berth types compatible with a vessel type"""
    compatibility_map = {
        'Container Ship': ['Containers', 'General Cargo'],
        'Container': ['Containers', 'General Cargo'],
        'Bulk Carrier': ['Dry Bulk/Coal', 'General Cargo', 'Iron Ore', 'Fertilizer/MOP'],
        'Dry Bulk': ['Dry Bulk/Coal', 'General Cargo', 'Iron Ore', 'Fertilizer/MOP'],
        'Tanker': ['Liquid Bulk', 'Gas Carrier'],
        'Liquid Bulk': ['Liquid Bulk', 'Gas Carrier'],
        'LPG/LNG Carrier': ['Gas Carrier', 'Liquid Bulk'],
        'Gas Carrier': ['Gas Carrier', 'Liquid Bulk'],
        'General Cargo': ['General Cargo', 'Containers', 'Dry Bulk/Coal', 'Fertilizer/MOP'],
        'Ro-Ro': ['General Cargo', 'Containers'],
        'Vehicle Carrier': ['General Cargo', 'Containers']
    }
    
    # Try exact match first
    for key in compatibility_map:
        if key.lower() in vessel_type.lower():
            return compatibility_map[key]
    
    # Default fallback
    return ['General Cargo']

def check_vessel_berth_compatibility(vessel, berth, safety_margin=1.15):
    """Check if vessel can physically use berth"""
    type_compatible = berth['Berth_Specialization'] in get_compatible_berth_types(vessel['vessel_type'])
    length_ok = vessel['vessel_length'] <= berth['Berth_Length'] * safety_margin
    draft_ok = vessel['vessel_draft'] <= berth['Berth_Depth_LowTide'] * safety_margin
    
    return type_compatible and length_ok and draft_ok

# =============================================================================
# 3. SERVICE TIME PREDICTION
# =============================================================================

def load_models():
    """Load trained ML models"""
    try:
        with open(f'{MODEL_DIR}container_model.pkl', 'rb') as f:
            container_model = pickle.load(f)
        print("✓ Container model loaded")
    except:
        container_model = None
        print("⚠ Container model not found - using fallback")
    
    try:
        with open(f'{MODEL_DIR}general_model.pkl', 'rb') as f:
            general_model = pickle.load(f)
        print("✓ General model loaded")
    except:
        general_model = None
        print("⚠ General model not found - using fallback")
    
    return container_model, general_model

def predict_service_time(vessel, container_model, general_model):
    """Predict service time using ML models or fallback logic"""
    is_container = 'container' in vessel['vessel_type'].lower()
    
    # Try ML prediction
    try:
        if is_container and container_model:
            model_pipeline = container_model
        elif general_model:
            model_pipeline = general_model
        else:
            raise Exception("No model available")
        
        # Prepare features
        vessel_df = pd.DataFrame([vessel])
        features = model_pipeline['features']
        X = vessel_df[features]
        
        # Transform and predict
        X_processed = model_pipeline['preprocessor'].transform(X)
        prediction = model_pipeline['model'].predict(X_processed)[0]
        
        return max(4, min(96, prediction))  # Bound between 4-96 hours
    
    except Exception as e:
        # Fallback to rule-based prediction
        return fallback_service_time_prediction(vessel)

def fallback_service_time_prediction(vessel):
    """Rule-based service time prediction"""
    base_times = {
        'container': 12,
        'bulk': 24,
        'tanker': 36,
        'liquid': 30,
        'gas': 30,
        'general': 18
    }
    
    vessel_type_lower = vessel['vessel_type'].lower()
    base_time = 18  # Default
    
    for key, time in base_times.items():
        if key in vessel_type_lower:
            base_time = time
            break
    
    # Adjust for cargo volume
    cargo_volume = vessel.get('cargo_volume', 20000)
    volume_factor = cargo_volume / 25000
    adjusted_time = base_time * (0.7 + volume_factor * 0.6)
    
    # Adjust for vessel size
    vessel_length = vessel.get('vessel_length', 200)
    size_factor = vessel_length / 250
    adjusted_time *= (0.8 + size_factor * 0.4)
    
    # Adjust for complexity
    if vessel.get('hazardous_cargo', 0) == 1:
        adjusted_time *= 1.3
    if vessel.get('requires_special_handling', 0) == 1:
        adjusted_time *= 1.2
    
    return max(6, min(96, adjusted_time))

# =============================================================================
# 4. OPTIMIZATION ENGINE
# =============================================================================

def run_optimization(vessels_df, berths_df, planning_days=7, time_step_hours=4):
    """Run berth allocation optimization without resource constraints"""
    
    # Sets
    V = vessels_df['vessel_id'].tolist()
    B = berths_df['Berth_Name'].tolist()
    TOTAL_STEPS = int(planning_days * 24 / time_step_hours)
    T = list(range(TOTAL_STEPS))
    
    print(f"\nOptimization setup:")
    print(f"  Vessels: {len(V)}")
    print(f"  Berths: {len(B)}")
    print(f"  Time steps: {TOTAL_STEPS} ({time_step_hours}h each)")
    
    # Parameters
    Service_Time_Steps = (vessels_df.set_index('vessel_id')['predicted_service_time'] / time_step_hours).apply(np.ceil).astype(int).to_dict()
    
    eta_series = vessels_df.set_index('vessel_id')['eta']
    min_eta = eta_series.min()
    ETA_Step = ((eta_series - min_eta).dt.total_seconds() / 3600 / time_step_hours).apply(np.floor).astype(int).to_dict()
    
    Priority_Weight = vessels_df.set_index('vessel_id')['priority_level'].map({
        'Critical': 10, 'High': 5, 'Medium': 2, 'Low': 1
    }).fillna(2).to_dict()
    
    # Build compatibility matrix
    V_compatible_B = {}
    for v in V:
        vessel_data = vessels_df[vessels_df['vessel_id'] == v].iloc[0].to_dict()
        compatible_berths = []
        
        for idx, berth in berths_df.iterrows():
            if check_vessel_berth_compatibility(vessel_data, berth):
                compatible_berths.append(berth['Berth_Name'])
        
        # Emergency fallback
        if not compatible_berths:
            largest_berths = berths_df.nlargest(3, 'Berth_Length')['Berth_Name'].tolist()
            compatible_berths = largest_berths
        
        V_compatible_B[v] = compatible_berths
    
    total_pairs = sum(len(berths) for berths in V_compatible_B.values())
    print(f"  Compatible vessel-berth pairs: {total_pairs}")
    
    # Create optimization problem
    prob = LpProblem("Berth_Allocation", LpMinimize)
    
    # Decision Variables
    X = LpVariable.dicts("BerthStart", 
                        ((v, b, t) for v in V for b in V_compatible_B[v] for t in T), 
                        0, 1, LpBinary)
    W = LpVariable.dicts("WaitingTime", V, lowBound=0)
    Y = LpVariable.dicts("NotAssigned", V, 0, 1, LpBinary)
    
    # Objective: Minimize waiting time + penalty for unassigned vessels
    UNASSIGNED_PENALTY = 1000
    prob += lpSum([W[v] * Priority_Weight[v] for v in V]) + \
            lpSum([Y[v] * UNASSIGNED_PENALTY * Priority_Weight[v] for v in V])
    
    # Constraints
    # 1. Each vessel assigned to one berth OR unassigned
    for v in V:
        prob += lpSum([X[v, b, t] for b in V_compatible_B[v] for t in T]) + Y[v] == 1
    
    # 2. No berth double-booking
    for b in B:
        for t in T:
            prob += lpSum([
                X[v, b, t_prime]
                for v in V for t_prime in T
                if b in V_compatible_B[v] and t_prime <= t < t_prime + Service_Time_Steps[v]
            ]) <= 1
    
    # 3. Vessel can't berth before ETA
    for v in V:
        prob += lpSum([t * X[v, b, t] for b in V_compatible_B[v] for t in T]) >= ETA_Step[v]
        
        # Calculate waiting time
        Actual_Start_Step = lpSum([t * X[v, b, t] for b in V_compatible_B[v] for t in T])
        prob += W[v] >= Actual_Start_Step - ETA_Step[v]
    
    # Solve
    print("\nSolving optimization...")
    prob.solve(PULP_CBC_CMD(msg=1, timeLimit=120))
    
    status = LpStatus[prob.status]
    print(f"Optimization status: {status}")
    
    return {
        'problem': prob,
        'variables': {'X': X, 'W': W, 'Y': Y},
        'sets': {'V': V, 'B': B, 'T': T},
        'parameters': {
            'V_compatible_B': V_compatible_B,
            'Service_Time_Steps': Service_Time_Steps,
            'min_eta': min_eta,
            'time_step_hours': time_step_hours,
            'Priority_Weight': Priority_Weight,
        },
        'input_data': {
            'vessels_df': vessels_df,
            'berths_df': berths_df
        },
        'status': status
    }

# =============================================================================
# 5. RESULTS EXTRACTION AND JSON GENERATION
# =============================================================================

def extract_schedule_to_json(optimization_result):
    """Extract optimization results and format as JSON"""
    
    prob = optimization_result['problem']
    
    if prob.status != 1:
        return {
            'status': 'FAILED',
            'message': 'Optimization could not find feasible solution',
            'assigned_vessels': [],
            'unassigned_vessels': [],
            'statistics': {}
        }
    
    from pulp import value
    
    X = optimization_result['variables']['X']
    W = optimization_result['variables']['W']
    Y = optimization_result['variables']['Y']
    V = optimization_result['sets']['V']
    V_compatible_B = optimization_result['parameters']['V_compatible_B']
    Service_Time_Steps = optimization_result['parameters']['Service_Time_Steps']
    min_eta = optimization_result['parameters']['min_eta']
    time_step_hours = optimization_result['parameters']['time_step_hours']
    vessels_df = optimization_result['input_data']['vessels_df']
    berths_df = optimization_result['input_data']['berths_df']
    
    Priority_Weight = optimization_result['parameters']['Priority_Weight']
    
    assigned_vessels = []
    unassigned_vessels = []
    
    for v in V:
        vessel_data = vessels_df[vessels_df['vessel_id'] == v].iloc[0]
        
        if value(Y[v]) == 1:
            # Unassigned vessel
            unassigned_vessels.append({
                'vessel_id': v,
                'vessel_name': vessel_data.get('vessel_name', 'N/A'),
                'vessel_type': vessel_data['vessel_type'],
                'vessel_length': float(vessel_data['vessel_length']),
                'vessel_draft': float(vessel_data['vessel_draft']),
                'cargo_type': vessel_data.get('cargo_type', 'N/A'),
                'cargo_volume': float(vessel_data.get('cargo_volume', 0)),
                'eta': vessel_data['eta'].isoformat(),
                'priority_level': vessel_data.get('priority_level', 'Medium'),
                'reason': 'No feasible berth allocation found',
                'compatible_berths': V_compatible_B[v]
            })
        else:
            # Find assigned berth and time
            for b in V_compatible_B[v]:
                for t in range(len(optimization_result['sets']['T'])):
                    if value(X[v, b, t]) == 1:
                        waiting_hours = value(W[v]) * time_step_hours
                        berthing_time = min_eta + pd.Timedelta(hours=t * time_step_hours)
                        service_hours = Service_Time_Steps[v] * time_step_hours
                        departure_time = berthing_time + pd.Timedelta(hours=service_hours)
                        
                        # Get berth details
                        berth_info = berths_df[berths_df['Berth_Name'] == b].iloc[0]
                        
                        assigned_vessels.append({
                            'vessel_id': v,
                            'vessel_name': vessel_data.get('vessel_name', 'N/A'),
                            'imo_number': vessel_data.get('imo_number', 'N/A'),
                            'vessel_type': vessel_data['vessel_type'],
                            'vessel_length': float(vessel_data['vessel_length']),
                            'vessel_beam': float(vessel_data.get('vessel_beam', 0)),
                            'vessel_draft': float(vessel_data['vessel_draft']),
                            'gross_tonnage': float(vessel_data.get('gross_tonnage', 0)),
                            'cargo_type': vessel_data.get('cargo_type', 'N/A'),
                            'cargo_volume': float(vessel_data.get('cargo_volume', 0)),
                            'number_of_containers': int(vessel_data.get('number_of_containers', 0)),
                            'hazardous_cargo': bool(vessel_data.get('hazardous_cargo', False)),
                            'priority_level': vessel_data.get('priority_level', 'Medium'),
                            'eta': vessel_data['eta'].isoformat(),
                            'berthing_time': berthing_time.isoformat(),
                            'departure_time': departure_time.isoformat(),
                            'waiting_time_hours': round(waiting_hours, 2),
                            'service_time_hours': round(service_hours, 2),
                            'assigned_berth': b,
                            'berth_specialization': berth_info['Berth_Specialization'],
                            'berth_length': float(berth_info['Berth_Length']),
                            'berth_depth': float(berth_info['Berth_Depth_LowTide']),
                            'berth_exposure': berth_info['Berth_Exposure'],
                            'shore_power_available': bool(berth_info['Shore_Power_Available']),
                            'shipping_line': vessel_data.get('shipping_line', 'N/A'),
                            'agent_name': vessel_data.get('agent_name', 'N/A')
                        })
                        break
                else:
                    continue
                break
    
    # Sort by berthing time
    assigned_vessels.sort(key=lambda x: x['berthing_time'])
    
    # Calculate statistics
    total_vessels = len(V)
    assigned_count = len(assigned_vessels)
    unassigned_count = len(unassigned_vessels)
    
    total_waiting_time = sum(v['waiting_time_hours'] for v in assigned_vessels)
    avg_waiting_time = total_waiting_time / assigned_count if assigned_count > 0 else 0
    
    total_service_time = sum(v['service_time_hours'] for v in assigned_vessels)
    
    # Berth utilization
    berth_usage = {}
    for vessel in assigned_vessels:
        berth = vessel['assigned_berth']
        berth_usage[berth] = berth_usage.get(berth, 0) + vessel['service_time_hours']
    
    # Vessel type breakdown
    vessel_type_counts = {}
    for vessel in assigned_vessels:
        vtype = vessel['vessel_type']
        vessel_type_counts[vtype] = vessel_type_counts.get(vtype, 0) + 1
    
    output = {
        'status': 'SUCCESS',
        'optimization_timestamp': datetime.now().isoformat(),
        'planning_horizon': {
            'start_date': min_eta.isoformat(),
            'end_date': (min_eta + pd.Timedelta(days=7)).isoformat(),
            'duration_days': 7
        },
        'summary': {
            'total_vessels': total_vessels,
            'assigned_vessels': assigned_count,
            'unassigned_vessels': unassigned_count,
            'service_rate_percent': round((assigned_count / total_vessels * 100), 2),
            'total_waiting_time_hours': round(total_waiting_time, 2),
            'average_waiting_time_hours': round(avg_waiting_time, 2),
            'total_service_time_hours': round(total_service_time, 2)
        },
        'berth_utilization': [
            {
                'berth_name': berth,
                'occupied_hours': round(hours, 2),
                'utilization_percent': round((hours / (7 * 24)) * 100, 2)
            }
            for berth, hours in sorted(berth_usage.items(), key=lambda x: x[1], reverse=True)
        ],
        'vessel_type_distribution': vessel_type_counts,
        'assigned_vessels': assigned_vessels,
        'unassigned_vessels': unassigned_vessels
    }
    
    return output

# =============================================================================
# 6. OPTIMIZATION ENGINE WRAPPER
# =============================================================================

def run_berth_allocation(vessels_data, berths_data, planning_days=7):
    """
    Main function to run berth allocation optimization
    
    Args:
        vessels_data: List of vessel dictionaries
        berths_data: List of berth dictionaries  
        planning_days: Planning horizon in days
    """
    
    print("="*70)
    print("PORT BERTH ALLOCATION OPTIMIZER - API")
    print("="*70)
    
    # Validate required inputs
    if berths_data is None:
        raise ValueError("berths_data is required - provide berth information")
    
    # Load models
    print("\nLoading ML models...")
    container_model, general_model = load_models()
    
    # Convert vessels data to DataFrame
    vessels_df = pd.DataFrame(vessels_data)
    print(f"Loaded {len(vessels_df)} vessels")
    
    # Prepare vessel data
    required_cols = ['vessel_id', 'vessel_type', 'vessel_length', 'vessel_draft', 'eta']
    missing_cols = [col for col in required_cols if col not in vessels_df.columns]
    if missing_cols:
        raise ValueError(f"Missing required columns: {missing_cols}")
    
    # Convert ETA to datetime
    vessels_df['eta'] = pd.to_datetime(vessels_df['eta'])
    
    # Fill missing values with reasonable defaults
    if 'priority_level' in vessels_df.columns:
        vessels_df['priority_level'] = vessels_df['priority_level'].fillna('Medium')
    else:
        vessels_df['priority_level'] = 'Medium'
        
    if 'cargo_volume' in vessels_df.columns:
        vessels_df['cargo_volume'] = vessels_df['cargo_volume'].fillna(0)
    else:
        vessels_df['cargo_volume'] = 0
        
    if 'hazardous_cargo' in vessels_df.columns:
        vessels_df['hazardous_cargo'] = vessels_df['hazardous_cargo'].fillna(0)
    else:
        vessels_df['hazardous_cargo'] = 0
        
    if 'requires_special_handling' in vessels_df.columns:
        vessels_df['requires_special_handling'] = vessels_df['requires_special_handling'].fillna(0)
    else:
        vessels_df['requires_special_handling'] = 0
    
    # Predict service times
    print("\nPredicting service times...")
    vessels_df['predicted_service_time'] = vessels_df.apply(
        lambda row: predict_service_time(row.to_dict(), container_model, general_model),
        axis=1
    )
    
    print(f"Average predicted service time: {vessels_df['predicted_service_time'].mean():.1f} hours")
    
    # Load berth data
    if isinstance(berths_data, pd.DataFrame):
        berths_df = berths_data.copy()
    else:
        berths_df = pd.DataFrame(berths_data)
    
    print(f"\nPort berths available: {len(berths_df)}")
    
    # Run optimization
    print("\n" + "="*70)
    print("RUNNING OPTIMIZATION")
    print("="*70)
    
    optimization_result = run_optimization(vessels_df, berths_df, planning_days)
    
    # Extract results to JSON
    print("\n" + "="*70)
    print("GENERATING RESULTS")
    print("="*70)
    
    json_output = extract_schedule_to_json(optimization_result)
    
    return json_output

# =============================================================================
# 7. FLASK API ENDPOINTS
# =============================================================================

@app.route('/')
def home():
    """Home endpoint with API information"""
    return jsonify({
        'message': 'Port Berth Allocation Optimizer API',
        'version': '1.0',
        'endpoints': {
            '/optimize': 'POST - Run berth allocation optimization',
            '/optimize/example': 'GET - Example input data',
            '/coachinDetails': 'GET - Cochin port extraction data',
            '/health': 'GET - API health check',
            '/dashboard': 'GET - Web dashboard (static)'
        }
    })


@app.route('/dashboard')
def dashboard():
    """Serve the static dashboard HTML"""
    try:
        return app.send_static_file('dashboard.html')
    except Exception:
        # Fallback to reading file directly from static folder
        with open('static/dashboard.html', 'r', encoding='utf-8') as f:
            return f.read()

@app.route('/health')
def health_check():
    """Health check endpoint"""
    return jsonify({
        'status': 'healthy',
        'timestamp': datetime.now().isoformat()
    })

@app.route('/optimize', methods=['POST'])
def optimize_berth_allocation():
    """
    Main optimization endpoint
    Expected JSON structure:
    {
        "vessels": [
            {
                "vessel_id": "V001",
                "vessel_name": "Sea Explorer", 
                "vessel_type": "Container Ship",
                "vessel_length": 250.0,
                "vessel_draft": 12.5,
                "eta": "2024-01-15 08:00:00",
                "priority_level": "High"
            }
        ],
        "berths": [
            {
                "Berth_Name": "OB-1",
                "Berth_Specialization": "Dry Bulk/Coal",
                "Berth_Length": 300.0,
                "Berth_Depth_LowTide": 18.1,
                "Berth_Exposure": "HIGH",
                "Shore_Power_Available": false
            }
        ],
        "planning_days": 7
    }
    """
    try:
        # Get JSON data from request
        data = request.get_json()
        
        if not data:
            return jsonify({
                'error': 'No JSON data provided',
                'status': 'ERROR'
            }), 400
        
        # Validate required fields
        required_fields = ['vessels', 'berths']
        for field in required_fields:
            if field not in data:
                return jsonify({
                    'error': f'Missing required field: {field}',
                    'status': 'ERROR'
                }), 400
        
        vessels = data['vessels']
        berths = data['berths']
        planning_days = data.get('planning_days', 7)
        
        # Validate vessels data
        if not isinstance(vessels, list) or len(vessels) == 0:
            return jsonify({
                'error': 'Vessels data must be a non-empty list',
                'status': 'ERROR'
            }), 400
        
        # Validate berths data
        if not isinstance(berths, list) or len(berths) == 0:
            return jsonify({
                'error': 'Berths data must be a non-empty list',
                'status': 'ERROR'
            }), 400
        
        print(f"Received optimization request:")
        print(f"  Vessels: {len(vessels)}")
        print(f"  Berths: {len(berths)}")
        print(f"  Planning days: {planning_days}")
        
        # Run optimization
        result = run_berth_allocation(
            vessels_data=vessels,
            berths_data=berths,
            planning_days=planning_days
        )
        
        return jsonify(result)
        
    except Exception as e:
        print(f"Error in optimization: {str(e)}")
        print(traceback.format_exc())
        
        return jsonify({
            'status': 'ERROR',
            'error': str(e),
            'timestamp': datetime.now().isoformat()
        }), 500

@app.route('/optimize/example', methods=['GET'])
def get_example_data():
    """Get example input data structure"""
    extractor = coachinShipExtractor.CochinPortDataExtractor()
    result = extractor.generate_final_json()
    return jsonify(result)


@app.route('/coachinDetails', methods=['GET'])
def get_cochin_details():
    """Get Cochin port details"""
    extractor = coachinShipExtractor.CochinPortDataExtractor()
    result = extractor.get_manual_berthing_plan()
    return jsonify(result)


# =============================================================================
# 8. ERROR HANDLERS
# =============================================================================

@app.errorhandler(404)
def not_found(error):
    return jsonify({
        'error': 'Endpoint not found',
        'status': 'ERROR'
    }), 404

@app.errorhandler(405)
def method_not_allowed(error):
    return jsonify({
        'error': 'Method not allowed',
        'status': 'ERROR'
    }), 405

@app.errorhandler(500)
def internal_server_error(error):
    return jsonify({
        'error': 'Internal server error',
        'status': 'ERROR'
    }), 500


# =============================================================================
# 9. MAIN EXECUTION
# =============================================================================

if __name__ == '__main__':
    print("Starting Port Berth Allocation Optimizer API...")
    print("Endpoints:")
    print("  GET  / - API information")
    print("  GET  /health - Health check") 
    print("  POST /optimize - Run optimization")
    print("  GET  /optimize/example - Example input data")
    
    app.run(host='0.0.0.0', port=5000, debug=True)