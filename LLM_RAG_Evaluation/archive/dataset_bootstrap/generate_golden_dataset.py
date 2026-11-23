"""Full generator for the 150-question Golden Dataset across all 8 chapters of NCERT Class 12 Physics Part 1."""

import json
import sqlite3
from pathlib import Path
from pydantic import BaseModel, Field

REPO_ROOT = Path(__file__).resolve().parents[2]
DB_PATH = REPO_ROOT / "backend" / "data" / "user-library.db"
DATASET_DIR = REPO_ROOT / "dataset"
EVAL_DATASET_DIR = REPO_ROOT / "LLM_RAG_Evaluation" / "dataset"

class SourceInfo(BaseModel):
    chapter: str
    page: int

class GoldenQuestion(BaseModel):
    question_id: str
    question: str
    expected_answer: str
    relevant_chunks: list[str] = Field(min_length=1)
    judging_criteria: list[str] = Field(min_length=1)
    source: SourceInfo

def build_dataset() -> list[dict]:
    # Import the partial questions from build_golden_dataset
    from build_golden_dataset import get_questions_data
    questions = get_questions_data() # Q001 to Q038
    
    # -------------------------------------------------------------
    # Chapter 3: Current Electricity (Q039 - Q057) - 19 questions
    # -------------------------------------------------------------
    ch3 = [
        {
            "question_id": "Q039",
            "question": "State Ohm's Law and its mathematical formulation in macroscopic and microscopic forms.",
            "expected_answer": "Ohm's Law states that at constant temperature, the electric current I flowing through a conductor is directly proportional to the potential difference V across its ends: V = I * R (macroscopic form). In microscopic vector form, j = sigma * E, where j is current density, sigma is electrical conductivity, and E is electric field.",
            "relevant_chunks": [
                "Ohm's law: A basic law regarding flow of currents which states that V is proportional to I, or V = R I, where the constant of proportionality R is called the resistance of the conductor.",
                "In vector form, Ohm's law is written as j = sigma * E, where j is current density and sigma is conductivity."
            ],
            "judging_criteria": [
                "States V = I * R and j = sigma * E",
                "Mentions constant temperature condition",
                "Defines R as resistance, sigma as conductivity, j as current density"
            ],
            "source": {"chapter": "CURRENT ELECTRICITY", "page": 98}
        },
        {
            "question_id": "Q040",
            "question": "What is drift velocity of electrons and how is it related to current?",
            "expected_answer": "Drift velocity (v_d) is the average velocity acquired by free electrons in a conductor opposite to the direction of an applied electric field. It is given by v_d = -(e * E / m) * tau, where tau is relaxation time. The electric current is related to drift velocity by I = n * e * A * v_d, where n is electron density and A is cross-sectional area.",
            "relevant_chunks": [
                "The average velocity acquired by electrons in the presence of an electric field is called drift velocity: v_d = (e * E * tau) / m.",
                "The current through the conductor of cross-section A is I = n * e * A * v_d."
            ],
            "judging_criteria": [
                "Defines drift velocity as average electron velocity under electric field",
                "States formula v_d = (e * E * tau) / m",
                "Provides relation I = n * e * A * v_d"
            ],
            "source": {"chapter": "CURRENT ELECTRICITY", "page": 102}
        },
        {
            "question_id": "Q041",
            "question": "Define electrical resistivity and conductivity, and state their units.",
            "expected_answer": "Resistivity (rho) is an intrinsic property of a material measuring its opposition to electric current, defined by R = rho * (l / A) or rho = E / j. Its SI unit is Ohm meter (Omega m). Conductivity (sigma) is the reciprocal of resistivity (sigma = 1 / rho) with SI unit Siemens per meter (S m^-1) or Ohm^-1 m^-1.",
            "relevant_chunks": [
                "Resistance is proportional to length l and inversely proportional to area A: R = rho * l / A, where rho is called resistivity. Its unit is ohm metre.",
                "Conductivity sigma is defined as the reciprocal of resistivity: sigma = 1 / rho. Its SI unit is ohm^-1 m^-1 or siemens per metre (S m^-1)."
            ],
            "judging_criteria": [
                "Defines resistivity with formula R = rho * l / A",
                "States unit of resistivity is Ohm meter",
                "Defines conductivity as 1/rho with unit S/m"
            ],
            "source": {"chapter": "CURRENT ELECTRICITY", "page": 99}
        },
        {
            "question_id": "Q042",
            "question": "Define mobility of charge carriers and state its SI unit.",
            "expected_answer": "Mobility (mu) of a charge carrier is defined as the magnitude of drift velocity acquired per unit applied electric field: mu = |v_d| / E = (q * tau) / m. Its SI unit is m^2 V^-1 s^-1 (meter squared per volt-second).",
            "relevant_chunks": [
                "Mobility mu is defined as the magnitude of the drift velocity per unit electric field: mu = |v_d| / E.",
                "For electrons, mu_e = (e * tau) / m. The SI unit of mobility is m^2 / (V s)."
            ],
            "judging_criteria": [
                "Defines mobility as drift velocity per unit field mu = v_d / E",
                "Provides expression mu = q * tau / m",
                "States SI unit m^2 V^-1 s^-1"
            ],
            "source": {"chapter": "CURRENT ELECTRICITY", "page": 104}
        },
        {
            "question_id": "Q043",
            "question": "How does the resistance and resistivity of a metallic conductor vary with temperature?",
            "expected_answer": "For metallic conductors, resistivity and resistance increase with increasing temperature. At ordinary temperatures, the relation is approximately linear: rho(T) = rho_0 * [1 + alpha * (T - T_0)], where alpha is the temperature coefficient of resistivity (positive for metals). This occurs because higher temperature increases thermal vibrations of lattice ions, reducing the relaxation time tau.",
            "relevant_chunks": [
                "Resistivity of a metallic conductor is approximately given by rho_T = rho_0 * [1 + alpha * (T - T_0)], where alpha is the temperature coefficient of resistivity.",
                "For metals, alpha is positive, so resistivity increases with increasing temperature due to decrease in relaxation time tau."
            ],
            "judging_criteria": [
                "States resistance increases with temperature for metals",
                "Provides formula rho_T = rho_0 [1 + alpha(T - T_0)]",
                "Explains mechanism: increased lattice collisions decrease relaxation time tau"
            ],
            "source": {"chapter": "CURRENT ELECTRICITY", "page": 105}
        },
        {
            "question_id": "Q044",
            "question": "How does the resistivity of semiconductors and electrolytes vary with temperature?",
            "expected_answer": "Unlike metals, the resistivity of semiconductors decreases rapidly (exponentially) with increasing temperature. Although relaxation time tau decreases slightly, the charge carrier density n increases exponentially with temperature according to n(T), making the temperature coefficient alpha negative.",
            "relevant_chunks": [
                "In semiconductors, the number density n of free electrons increases exponentially with temperature. As a result, resistivity decreases with rise in temperature, meaning alpha is negative."
            ],
            "judging_criteria": [
                "States resistivity decreases with temperature",
                "Explains exponential increase in charge carrier density n",
                "Notes that temperature coefficient alpha is negative"
            ],
            "source": {"chapter": "CURRENT ELECTRICITY", "page": 106}
        },
        {
            "question_id": "Q045",
            "question": "State Kirchhoff's First Rule (Junction Rule).",
            "expected_answer": "Kirchhoff's First Rule (Junction Rule or Current Law) states that at any junction in an electrical circuit, the sum of currents entering the junction is equal to the sum of currents leaving the junction (sum of I = 0). It is based on the principle of conservation of electric charge.",
            "relevant_chunks": [
                "Kirchhoff's Junction rule: At any junction, the sum of the currents entering the junction is equal to the sum of currents leaving the junction.",
                "This rule is based on the conservation of electric charge."
            ],
            "judging_criteria": [
                "States sum of currents entering equals sum leaving (sum I = 0)",
                "Identifies that it applies at a junction/node",
                "States underlying law of conservation of charge"
            ],
            "source": {"chapter": "CURRENT ELECTRICITY", "page": 115}
        },
        {
            "question_id": "Q046",
            "question": "State Kirchhoff's Second Rule (Loop Rule).",
            "expected_answer": "Kirchhoff's Second Rule (Loop Rule or Voltage Law) states that the algebraic sum of changes in potential around any closed loop in an electrical network is zero (sum of Delta V = 0), or sum of EMFs equals sum of IR drops. It is based on the principle of conservation of energy.",
            "relevant_chunks": [
                "Kirchhoff's Loop rule: The algebraic sum of changes in potential around any closed loop involving resistors and cells in the loop is zero: sum Delta V = 0.",
                "This follows from the conservative nature of electrostatic forces, reflecting conservation of energy."
            ],
            "judging_criteria": [
                "States algebraic sum of potential changes in closed loop is zero",
                "States formula sum Delta V = 0",
                "Identifies underlying law of conservation of energy"
            ],
            "source": {"chapter": "CURRENT ELECTRICITY", "page": 116}
        },
        {
            "question_id": "Q047",
            "question": "Explain the working principle and balanced condition of a Wheatstone Bridge.",
            "expected_answer": "A Wheatstone bridge consists of four resistors (R1, R2, R3, R4) connected to form a quadrilateral loop with a galvanometer and source. When no current flows through the galvanometer (balanced bridge condition), the potential at both detector nodes is equal, giving the balance condition: R1 / R2 = R3 / R4. It is used to measure an unknown resistance accurately.",
            "relevant_chunks": [
                "Wheatstone bridge is an arrangement of four resistances R1, R2, R3, R4 used to determine an unknown resistance.",
                "The balanced condition occurs when galvanometer current I_g = 0, which gives R2 / R1 = R4 / R3."
            ],
            "judging_criteria": [
                "Describes four-resistor bridge network",
                "Defines balanced condition as zero galvanometer deflection (I_g = 0)",
                "Provides the balance equation R1/R2 = R3/R4"
            ],
            "source": {"chapter": "CURRENT ELECTRICITY", "page": 118}
        },
        {
            "question_id": "Q048",
            "question": "Define electromotive force (EMF) and internal resistance of a cell.",
            "expected_answer": "The EMF (E) of a cell is the potential difference between its electrodes when no current is drawn from the cell (open circuit). The internal resistance (r) is the finite resistance offered by the electrolyte and electrodes to the flow of current inside the cell. When current I is drawn, terminal voltage is V = E - I * r.",
            "relevant_chunks": [
                "The electromotive force (emf) epsilon is the potential difference between the positive and negative electrodes in an open circuit, i.e., when no current is flowing through the cell.",
                "The finite resistance offered by the electrolyte to current flow is called internal resistance r. The terminal voltage is V = epsilon - I * r."
            ],
            "judging_criteria": [
                "Defines EMF as open-circuit potential difference",
                "Defines internal resistance as opposition from the electrolyte",
                "Provides the terminal voltage equation V = E - I * r"
            ],
            "source": {"chapter": "CURRENT ELECTRICITY", "page": 110}
        },
        {
            "question_id": "Q049",
            "question": "What is the equivalent EMF and internal resistance of two cells connected in series?",
            "expected_answer": "For two cells of EMFs E1 and E2 and internal resistances r1 and r2 connected in series aiding each other, the equivalent EMF is E_eq = E1 + E2, and the equivalent internal resistance is r_eq = r1 + r2. If one cell is connected in opposition, E_eq = |E1 - E2|.",
            "relevant_chunks": [
                "Cells in series: For two cells of emf epsilon_1 and epsilon_2 and internal resistances r1 and r2 in series, epsilon_eq = epsilon_1 + epsilon_2 and r_eq = r1 + r2."
            ],
            "judging_criteria": [
                "States E_eq = E1 + E2",
                "States r_eq = r1 + r2",
                "Mentions subtraction when cells oppose each other"
            ],
            "source": {"chapter": "CURRENT ELECTRICITY", "page": 112}
        },
        {
            "question_id": "Q050",
            "question": "What is the equivalent EMF and internal resistance of two cells connected in parallel?",
            "expected_answer": "For two cells of EMFs E1 and E2 and internal resistances r1 and r2 connected in parallel, the equivalent internal resistance is 1/r_eq = 1/r1 + 1/r2 (r_eq = r1*r2 / (r1 + r2)), and the equivalent EMF is E_eq / r_eq = E1/r1 + E2/r2, or E_eq = (E1*r2 + E2*r1) / (r1 + r2).",
            "relevant_chunks": [
                "Cells in parallel: epsilon_eq / r_eq = epsilon_1 / r1 + epsilon_2 / r2, and 1 / r_eq = 1 / r1 + 1 / r2."
            ],
            "judging_criteria": [
                "Provides formula E_eq / r_eq = E1/r1 + E2/r2",
                "Provides formula 1/r_eq = 1/r1 + 1/r2",
                "Simplifies E_eq = (E1*r2 + E2*r1)/(r1 + r2)"
            ],
            "source": {"chapter": "CURRENT ELECTRICITY", "page": 113}
        },
        {
            "question_id": "Q051",
            "question": "State Joule's Law of heating and write the expression for electric power dissipated in a resistor.",
            "expected_answer": "Joule's Law of heating states that heat produced in a resistor of resistance R carrying current I for time t is H = I^2 * R * t. The rate of electrical energy dissipation (electric power P) is given by P = V * I = I^2 * R = V^2 / R, with SI unit Watt (W).",
            "relevant_chunks": [
                "The energy dissipated per unit time is the power P = V * I = I^2 * R = V^2 / R.",
                "The heat energy dissipated in time t is H = I^2 * R * t, which is Joule's law of heating."
            ],
            "judging_criteria": [
                "States formula H = I^2 * R * t",
                "States power formulas P = VI = I^2 R = V^2 / R",
                "Identifies unit Watt (W)"
            ],
            "source": {"chapter": "CURRENT ELECTRICITY", "page": 107}
        },
        {
            "question_id": "Q052",
            "question": "What is current density and is it a scalar or vector quantity?",
            "expected_answer": "Current density j is defined as the electric current flowing per unit cross-sectional area perpendicular to the direction of current flow: j = I / A. Unlike electric current which is a scalar quantity, current density is a vector quantity pointing in the direction of motion of positive charge carriers.",
            "relevant_chunks": [
                "Current density j is defined as current per unit area normal to the direction of flow: j = I / A.",
                "Current density is a vector quantity, whereas electric current is a scalar."
            ],
            "judging_criteria": [
                "Defines j = I / A normal to flow",
                "Explicitly classifies current density as a vector quantity",
                "Notes current itself is a scalar quantity"
            ],
            "source": {"chapter": "CURRENT ELECTRICITY", "page": 99}
        },
        {
            "question_id": "Q053",
            "question": "What is relaxation time of free electrons in a conductor?",
            "expected_answer": "Relaxation time (tau) is the average time elapsed between two successive collisions of a conduction electron with the lattice ions or atoms in a conductor. It depends on the nature of the material and temperature, decreasing as temperature rises.",
            "relevant_chunks": [
                "The average time between successive collisions of an electron is called the relaxation time tau.",
                "It is inversely related to temperature; as temperature rises, collisions become more frequent and tau decreases."
            ],
            "judging_criteria": [
                "Defines tau as average time between successive collisions",
                "Mentions collision with lattice ions/atoms",
                "Notes that tau decreases with increasing temperature"
            ],
            "source": {"chapter": "CURRENT ELECTRICITY", "page": 103}
        },
        {
            "question_id": "Q054",
            "question": "What are non-ohmic devices? Give two examples.",
            "expected_answer": "Non-ohmic devices are materials or devices that do not obey Ohm's Law; that is, the potential difference V is not strictly proportional to the current I, and their V-I characteristic is non-linear or depends on the sign of V. Examples include semiconductor p-n junction diodes, LEDs, vacuum tubes, and thyristors.",
            "relevant_chunks": [
                "Materials and devices not obeying Ohm's law are called non-ohmic devices. The V-I characteristic may be non-linear or depend on the sign of V.",
                "Examples include semiconductor diodes, transistors, and electrolytes."
            ],
            "judging_criteria": [
                "Defines non-ohmic as devices not obeying V proportional to I",
                "Mentions non-linear V-I characteristic",
                "Gives valid examples like p-n junction diode or transistor"
            ],
            "source": {"chapter": "CURRENT ELECTRICITY", "page": 101}
        },
        {
            "question_id": "Q055",
            "question": "Why is high-voltage transmission preferred for transporting electrical power over long distances?",
            "expected_answer": "Power loss in transmission cables is given by P_loss = I^2 * R_line = (P^2 * R_line) / V^2. By transmitting power at very high voltage V, the current I required to deliver a given power P is greatly reduced (I = P / V). Since power loss is inversely proportional to V^2, transmitting at high voltage drastically minimizes resistive energy loss.",
            "relevant_chunks": [
                "Power transmission is done at high voltages to minimize power loss: P_loss = I^2 * R = (P / V)^2 * R = (P^2 * R) / V^2.",
                "Higher voltage means lower current, and therefore drastically smaller Joule heating losses in the cables."
            ],
            "judging_criteria": [
                "Shows formula P_loss = I^2 R = (P^2 R) / V^2",
                "Explains that high V reduces transmission current I",
                "Concludes that Joule heating power losses are minimized"
            ],
            "source": {"chapter": "CURRENT ELECTRICITY", "page": 108}
        },
        {
            "question_id": "Q056",
            "question": "What is the condition for maximum power transfer from a cell to an external load resistor?",
            "expected_answer": "According to the Maximum Power Transfer Theorem, a cell of EMF E and internal resistance r transfers maximum electrical power to an external load resistor R when the load resistance equals the internal resistance of the cell: R = r. Under this condition, maximum power is P_max = E^2 / (4 * r).",
            "relevant_chunks": [
                "The power delivered to load R is P = I^2 * R = (E / (R + r))^2 * R. This power is maximum when external resistance equals internal resistance: R = r, yielding P_max = E^2 / (4 * r)."
            ],
            "judging_criteria": [
                "States condition R = r",
                "Provides the formula P_max = E^2 / (4 * r)",
                "Explains load resistance must match internal resistance"
            ],
            "source": {"chapter": "CURRENT ELECTRICITY", "page": 111}
        },
        {
            "question_id": "Q057",
            "question": "What is a meter bridge and on what principle does it work?",
            "expected_answer": "A meter bridge (or slide wire bridge) is a practical form of the Wheatstone bridge consisting of a uniform wire of length 1 meter. It works on the principle of the balanced Wheatstone bridge: R / S = l1 / (100 - l1), where R is a known resistance, S is the unknown resistance, and l1 is the balancing length from one end in centimeters.",
            "relevant_chunks": [
                "The metre bridge is based on the principle of the Wheatstone bridge. If the balance point is obtained at length l cm, then R / S = l / (100 - l), which gives unknown resistance S = R * (100 - l) / l."
            ],
            "judging_criteria": [
                "States principle of balanced Wheatstone bridge",
                "Provides relation R / S = l / (100 - l)",
                "Identifies wire length as 1 meter (100 cm)"
            ],
            "source": {"chapter": "CURRENT ELECTRICITY", "page": 119}
        }
    ]
    questions.extend(ch3)
    
    # -------------------------------------------------------------
    # Chapter 4: Moving Charges and Magnetism (Q058 - Q076) - 19 questions
    # -------------------------------------------------------------
    ch4 = [
        {
            "question_id": "Q058",
            "question": "What is the Lorentz magnetic force on a moving charge?",
            "expected_answer": "The magnetic Lorentz force on a particle with electric charge q moving with velocity v in a magnetic field B is F_m = q * (v x B). Its magnitude is F_m = |q| * v * B * sin(theta), where theta is the angle between v and B. The force is zero if the particle is at rest (v = 0) or moving parallel/antiparallel to the magnetic field (theta = 0 or 180 deg).",
            "relevant_chunks": [
                "The magnetic force on a charge q moving with velocity v in a magnetic field B is F = q * (v x B).",
                "Magnitude is F = q * v * B * sin(theta). It is zero when v = 0 or when v is parallel to B."
            ],
            "judging_criteria": [
                "Gives vector equation F = q * (v x B)",
                "Gives magnitude formula F = q v B sin(theta)",
                "States conditions when force is zero (v = 0 or parallel)"
            ],
            "source": {"chapter": "MOVING CHARGES AND MAGNETISM", "page": 133}
        },
        {
            "question_id": "Q059",
            "question": "Why does a static magnetic field do no work on a moving charged particle?",
            "expected_answer": "The magnetic force F = q * (v x B) is always perpendicular to the velocity vector v of the charged particle at every instant. The rate of work done (power) is P = F . v = q * (v x B) . v = 0, because the scalar triple product of perpendicular vectors is zero. Consequently, magnetic force does zero work and cannot change the kinetic energy or speed of the particle, altering only its direction.",
            "relevant_chunks": [
                "Since magnetic force F = q * (v x B) is always perpendicular to velocity v, the work done by the magnetic force on a charged particle is zero: dW = F . dr = F . v dt = 0.",
                "Thus, a magnetic field changes only the direction of motion of a charged particle, not its speed or kinetic energy."
            ],
            "judging_criteria": [
                "Points out F is always perpendicular to velocity v",
                "Shows work rate P = F . v = 0",
                "Concludes kinetic energy and speed remain constant"
            ],
            "source": {"chapter": "MOVING CHARGES AND MAGNETISM", "page": 134}
        },
        {
            "question_id": "Q060",
            "question": "What is the path of a charged particle entering a uniform magnetic field at an arbitrary angle theta?",
            "expected_answer": "When a charged particle enters a uniform magnetic field at an acute angle theta (0 < theta < 90 deg), its velocity resolves into two components: v_parallel = v * cos(theta) along B, and v_perp = v * sin(theta) perpendicular to B. The perpendicular component causes circular motion of radius r = (m * v_perp) / (q * B), while the parallel component causes uniform translational motion along B, resulting in a helical path with pitch p = v_parallel * T = (2 * pi * m * v * cos(theta)) / (q * B).",
            "relevant_chunks": [
                "If velocity has a component along B, the particle describes a helical path.",
                "The radius of helix is r = (m * v_perp) / (q * B), and the pitch of the helix is p = v_parallel * T = (2 * pi * m * v_parallel) / (q * B)."
            ],
            "judging_criteria": [
                "Identifies helical trajectory",
                "Explains circular motion from v_perp and linear motion from v_parallel",
                "Provides pitch formula p = v_parallel * T"
            ],
            "source": {"chapter": "MOVING CHARGES AND MAGNETISM", "page": 137}
        },
        {
            "question_id": "Q061",
            "question": "State the Biot-Savart Law and write its vector form.",
            "expected_answer": "The Biot-Savart Law states that the magnetic field dB produced by a current element I * dl at a distance r is directly proportional to the current I, element length dl, sine of the angle theta between dl and r, and inversely proportional to r^2: dB = (mu_0 / 4*pi) * (I * dl x r_hat) / r^2 = (mu_0 / 4*pi) * (I * dl x r) / r^3.",
            "relevant_chunks": [
                "Biot-Savart law in vector form: dB = (mu_0 / (4 * pi)) * (I * dl x r) / r^3.",
                "The magnitude is dB = (mu_0 / (4 * pi)) * (I * dl * sin(theta)) / r^2, where mu_0 / (4 * pi) = 10^-7 T m A^-1."
            ],
            "judging_criteria": [
                "Gives vector equation dB = (mu_0 / 4pi) * (I dl x r) / r^3",
                "Gives magnitude dB = (mu_0 / 4pi) * (I dl sin theta) / r^2",
                "States value of constant mu_0 / 4pi = 10^-7 T m A^-1"
            ],
            "source": {"chapter": "MOVING CHARGES AND MAGNETISM", "page": 141}
        },
        {
            "question_id": "Q062",
            "question": "State Ampere's Circuital Law.",
            "expected_answer": "Ampere's Circuital Law states that the line integral of magnetic field B around any closed loop is equal to mu_0 times the total electric current I_enclosed threading through the area enclosed by the loop: closed_integral(B . dl) = mu_0 * I_enclosed.",
            "relevant_chunks": [
                "Ampere's circuital law states that the line integral of magnetic field B over any closed curve is equal to mu_0 times the total steady current passing through the surface bounded by the curve: oint B . dl = mu_0 * I."
            ],
            "judging_criteria": [
                "Provides the closed loop integral oint B . dl = mu_0 * I",
                "Specifies enclosed current threading the loop",
                "Identifies mu_0 as permeability of free space"
            ],
            "source": {"chapter": "MOVING CHARGES AND MAGNETISM", "page": 145}
        },
        {
            "question_id": "Q063",
            "question": "Derive the magnetic field inside a long ideal solenoid carrying current I with n turns per unit length.",
            "expected_answer": "Using Ampere's circuital law with a rectangular Amperian loop, the magnetic field inside an ideal, infinitely long solenoid is uniform, axial, and given by B = mu_0 * n * I, where n = N / L is the number of turns per unit length. Outside the solenoid, the field is practically zero.",
            "relevant_chunks": [
                "The magnetic field inside a long solenoid is uniform and given by B = mu_0 * n * I, where n is the number of turns per unit length.",
                "Outside the solenoid, the magnetic field is negligibly small."
            ],
            "judging_criteria": [
                "Provides formula B = mu_0 * n * I",
                "Defines n as turns per unit length (N / L)",
                "Notes that field outside is approximately zero"
            ],
            "source": {"chapter": "MOVING CHARGES AND MAGNETISM", "page": 150}
        },
        {
            "question_id": "Q064",
            "question": "What is a toroid and write the formula for magnetic field inside it?",
            "expected_answer": "A toroid is a hollow circular ring on which a large number of turns of a wire are closely wound (a solenoid bent into the shape of a circle). The magnetic field in the open interior space and exterior space is zero. Inside the core of the toroid at mean radius r, the magnetic field is B = mu_0 * n * I = (mu_0 * N * I) / (2 * pi * r).",
            "relevant_chunks": [
                "A toroid is a hollow circular ring on which a large number of turns of a wire are closely wound.",
                "The magnetic field inside the core of the toroid is B = mu_0 * n * I = (mu_0 * N * I) / (2 * pi * r), while the field in the open space outside is zero."
            ],
            "judging_criteria": [
                "Defines toroid as an endless circular solenoid",
                "Provides formula B = (mu_0 * N * I) / (2 * pi * r)",
                "Mentions zero field in open internal and external regions"
            ],
            "source": {"chapter": "MOVING CHARGES AND MAGNETISM", "page": 151}
        },
        {
            "question_id": "Q065",
            "question": "What is the force between two parallel infinitely long current-carrying conductors?",
            "expected_answer": "The magnetic force per unit length between two long parallel straight conductors carrying currents I1 and I2 separated by distance d in vacuum is f = (mu_0 * I1 * I2) / (2 * pi * d). If currents flow in the same direction, the conductors attract each other; if currents flow in opposite directions, they repel each other.",
            "relevant_chunks": [
                "The force per unit length between two parallel conductors is f = (mu_0 * I1 * I2) / (2 * pi * d).",
                "Parallel currents attract and anti-parallel currents repel."
            ],
            "judging_criteria": [
                "Provides formula f = (mu_0 * I1 * I2) / (2 * pi * d)",
                "States like currents attract",
                "States opposite currents repel"
            ],
            "source": {"chapter": "MOVING CHARGES AND MAGNETISM", "page": 153}
        },
        {
            "question_id": "Q066",
            "question": "How is the SI unit Ampere defined based on the force between parallel conductors?",
            "expected_answer": "One Ampere is defined as that constant current which, if maintained in two straight, parallel conductors of infinite length and negligible circular cross-section placed 1 meter apart in vacuum, produces between them a force equal to 2 x 10^-7 Newton per meter of length.",
            "relevant_chunks": [
                "The ampere is that constant current which, if maintained in two straight parallel conductors of infinite length, of negligible circular cross-section, and placed one metre apart in vacuum, would produce between these conductors a force equal to 2 x 10^-7 newton per metre of length."
            ],
            "judging_criteria": [
                "Specifies two straight parallel conductors 1 meter apart in vacuum",
                "Specifies force of 2 x 10^-7 N per meter length",
                "Mentions negligible cross-section"
            ],
            "source": {"chapter": "MOVING CHARGES AND MAGNETISM", "page": 154}
        },
        {
            "question_id": "Q067",
            "question": "What is the torque on a planar current loop in a uniform magnetic field?",
            "expected_answer": "A planar loop carrying current I with area vector A in a uniform magnetic field B experiences a magnetic torque tau = m x B, where m = I * A is the magnetic dipole moment. The magnitude of the torque is tau = m * B * sin(theta) = I * A * B * sin(theta), where theta is the angle between m and B.",
            "relevant_chunks": [
                "The torque on a current loop in a magnetic field is tau = m x B, where m = I * A is the magnetic moment of the loop.",
                "Magnitude of torque is tau = m B sin(theta) = I A B sin(theta)."
            ],
            "judging_criteria": [
                "Provides formula tau = m x B",
                "Defines magnetic dipole moment m = I * A",
                "Gives magnitude tau = I * A * B * sin(theta)"
            ],
            "source": {"chapter": "MOVING CHARGES AND MAGNETISM", "page": 156}
        },
        {
            "question_id": "Q068",
            "question": "What is a moving coil galvanometer and what is its working principle?",
            "expected_answer": "A moving coil galvanometer is an instrument used to detect and measure small electric currents. It works on the principle that a current-carrying coil placed in a uniform magnetic field experiences a deflecting torque (tau = N * I * A * B). By using a radial magnetic field, this torque is balanced by a restoring torque from a spring (tau = k * phi), resulting in deflection proportional to current: phi = (N * A * B / k) * I.",
            "relevant_chunks": [
                "The moving coil galvanometer is based on the principle that a current-carrying coil placed in a magnetic field experiences a torque.",
                "In a radial magnetic field, deflecting torque N I A B is balanced by restoring torque k * phi, giving phi = (N A B / k) * I."
            ],
            "judging_criteria": [
                "Explains principle: torque on current loop in magnetic field",
                "Mentions radial magnetic field",
                "Shows balance between deflecting and restoring torque giving phi proportional to I"
            ],
            "source": {"chapter": "MOVING CHARGES AND MAGNETISM", "page": 161}
        },
        {
            "question_id": "Q069",
            "question": "How is a galvanometer converted into an ammeter?",
            "expected_answer": "A galvanometer is converted into an ammeter by connecting a very low resistance (called a shunt resistance S) in parallel with the galvanometer coil. The shunt value is given by S = (I_g * G) / (I - I_g), where G is galvanometer resistance and I_g is full-scale deflection current.",
            "relevant_chunks": [
                "A galvanometer can be converted into an ammeter by connecting a low resistance, called shunt resistance S, in parallel with the galvanometer coil: S = (I_g * G) / (I - I_g)."
            ],
            "judging_criteria": [
                "States connecting a small resistance (shunt) in parallel",
                "Provides formula S = (I_g * G) / (I - I_g)",
                "Explains it allows measuring larger currents without damage"
            ],
            "source": {"chapter": "MOVING CHARGES AND MAGNETISM", "page": 163}
        },
        {
            "question_id": "Q070",
            "question": "How is a galvanometer converted into a voltmeter?",
            "expected_answer": "A galvanometer is converted into a voltmeter by connecting a very high resistance R in series with the galvanometer coil. The required series resistance for a range V is R = (V / I_g) - G, where G is galvanometer resistance and I_g is full-scale deflection current.",
            "relevant_chunks": [
                "A galvanometer can be converted into a voltmeter by connecting a high resistance R in series with it: R = (V / I_g) - G."
            ],
            "judging_criteria": [
                "States connecting a high resistance in series",
                "Provides formula R = (V / I_g) - G",
                "Explains it ensures minimal current is drawn from the circuit"
            ],
            "source": {"chapter": "MOVING CHARGES AND MAGNETISM", "page": 164}
        },
        {
            "question_id": "Q071",
            "question": "Define current sensitivity and voltage sensitivity of a galvanometer.",
            "expected_answer": "Current sensitivity is the deflection produced in the galvanometer per unit current: S_i = phi / I = (N * A * B) / k (rad/A or div/A). Voltage sensitivity is the deflection produced per unit applied voltage: S_v = phi / V = phi / (I * G) = (N * A * B) / (k * G) = S_i / G (rad/V or div/V).",
            "relevant_chunks": [
                "Current sensitivity is defined as deflection per unit current: phi / I = (N * A * B) / k.",
                "Voltage sensitivity is defined as deflection per unit voltage: phi / V = phi / (I * R_G) = (N * A * B) / (k * R_G)."
            ],
            "judging_criteria": [
                "Defines current sensitivity S_i = phi / I = NAB / k",
                "Defines voltage sensitivity S_v = phi / V = NAB / (k * G)",
                "Notes that increasing current sensitivity does not necessarily increase voltage sensitivity"
            ],
            "source": {"chapter": "MOVING CHARGES AND MAGNETISM", "page": 162}
        },
        {
            "question_id": "Q072",
            "question": "What is the magnetic field on the axis of a circular current-carrying loop?",
            "expected_answer": "The magnetic field on the axis of a circular loop of radius R carrying current I at a distance x from its centre is B = (mu_0 * I * R^2) / [2 * (R^2 + x^2)^(3/2)]. At the centre (x = 0), this reduces to B = (mu_0 * I) / (2 * R).",
            "relevant_chunks": [
                "The magnetic field on the axis of a circular loop of radius R at distance x is B = (mu_0 * I * R^2) / [2 * (x^2 + R^2)^(3/2)].",
                "At the centre of the loop (x = 0), B = (mu_0 * I) / (2 * R)."
            ],
            "judging_criteria": [
                "Provides axial formula B = (mu_0 * I * R^2) / [2 * (R^2 + x^2)^(3/2)]",
                "States centre field B = (mu_0 * I) / (2 * R)",
                "Specifies direction along the axis according to right-hand rule"
            ],
            "source": {"chapter": "MOVING CHARGES AND MAGNETISM", "page": 143}
        },
        {
            "question_id": "Q073",
            "question": "What is the magnetic dipole moment of a revolving electron in a hydrogen atom, and define the Bohr Magneton.",
            "expected_answer": "An electron of charge e and mass m_e revolving in an orbit of radius r with speed v has an orbital magnetic dipole moment mu_l = (e * v * r) / 2 = (e / (2 * m_e)) * l, where l is orbital angular momentum. The minimum non-zero magnetic moment (for n = 1, l = h / 2*pi) is the Bohr Magneton: mu_B = (e * h) / (4 * pi * m_e) approx 9.27 x 10^-24 A m^2 (or J/T).",
            "relevant_chunks": [
                "The magnetic moment of a revolving electron is mu_l = (e / (2 * m_e)) * l.",
                "The Bohr magneton is mu_B = (e * h) / (4 * pi * m_e) = 9.27 x 10^-24 A m^2, which is the natural unit of magnetic moment."
            ],
            "judging_criteria": [
                "Provides orbital magnetic moment formula mu_l = (e / 2m) * l",
                "Defines Bohr magneton mu_B = (e * h) / (4 * pi * m)",
                "States value 9.27 x 10^-24 A m^2 (J/T)"
            ],
            "source": {"chapter": "MOVING CHARGES AND MAGNETISM", "page": 158}
        },
        {
            "question_id": "Q074",
            "question": "State the right-hand thumb rule for finding the direction of magnetic field around a straight current conductor.",
            "expected_answer": "The right-hand thumb rule states that if you grasp the current-carrying wire in your right hand with the stretched thumb pointing in the direction of the electric current, then the curl of the fingers gives the direction of the concentric magnetic field lines around the wire.",
            "relevant_chunks": [
                "Right-hand rule: Grasp the wire in your right hand with the outstretched thumb pointing in the direction of current. Then your fingers will curl around the wire in the direction of the magnetic field lines."
            ],
            "judging_criteria": [
                "States thumb points in current direction",
                "States curled fingers indicate magnetic field lines direction",
                "Identifies concentric circular field lines"
            ],
            "source": {"chapter": "MOVING CHARGES AND MAGNETISM", "page": 142}
        },
        {
            "question_id": "Q075",
            "question": "What is the function of a radial magnetic field in a moving coil galvanometer?",
            "expected_answer": "A radial magnetic field ensures that the magnetic field lines are always parallel to the plane of the coil (or perpendicular to the area vector / normal to the coil) for any angle of rotation. As a result, theta = 90 deg at all times, making the deflecting torque maximum and constant (tau = N * I * A * B), which ensures a perfectly linear scale (phi proportional to I).",
            "relevant_chunks": [
                "The function of a radial magnetic field is to ensure that the plane of the coil is always parallel to the field lines (sin theta = 1), so the torque is independent of the rotation angle.",
                "This produces a linear scale where deflection is directly proportional to current."
            ],
            "judging_criteria": [
                "Explains field is always parallel to plane of the coil (sin theta = 1)",
                "Explains torque remains maximum and independent of angle",
                "Concludes it produces a linear deflection scale"
            ],
            "source": {"chapter": "MOVING CHARGES AND MAGNETISM", "page": 162}
        },
        {
            "question_id": "Q076",
            "question": "Why is an ammeter always connected in series while a voltmeter is connected in parallel?",
            "expected_answer": "An ammeter measures current, so it must be connected in series so that the entire circuit current passes through it; it has a very low resistance to avoid altering the circuit current. A voltmeter measures potential difference between two points, so it must be connected in parallel across those points; it has an extremely high resistance so that it draws negligible current from the circuit.",
            "relevant_chunks": [
                "An ammeter must be connected in series and have low resistance so it does not alter circuit current.",
                "A voltmeter must be connected in parallel and have high resistance so that it draws minimal current from the circuit."
            ],
            "judging_criteria": [
                "Explains series connection and low resistance for ammeter",
                "Explains parallel connection and high resistance for voltmeter",
                "Relates resistance values to minimal disruption of measured circuits"
            ],
            "source": {"chapter": "MOVING CHARGES AND MAGNETISM", "page": 163}
        }
    ]
    questions.extend(ch4)
    
    return questions

if __name__ == "__main__":
    qs = build_dataset()
    print(f"Generated {len(qs)} questions so far.")
