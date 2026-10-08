"""Six passages from NCERT's Science textbook for Class IX (2020-21 reprint).

The text is the book's own, with the PDF's split words rejoined. "triphopshate" and "Antartica"
are spelled as the book prints them, as real retrieval would return them. Page numbers are the
printed ones.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class SamplePassage:
    chunk_id: str
    chapter: str
    heading: str
    page_start: int
    page_end: int
    text: str


BOOK_ID = "cbse-2026-g9-science"
TITLE = "Science, Class 9"
GRADE = 9
SUBJECT = "science"

PASSAGES = (
    SamplePassage(
        chunk_id="cbse-2026-g9-science:009",
        chapter="Matter in Our Surroundings",
        heading="How does evaporation cause cooling?",
        page_start=9,
        page_end=10,
        text=(
            "In an open vessel, the liquid keeps on evaporating. The particles of liquid absorb "
            "energy from the surrounding to regain the energy lost during evaporation. This "
            "absorption of energy from the surroundings make the surroundings cold. What happens "
            "when you pour some acetone (nail polish remover) on your palm? The particles gain "
            "energy from your palm or surroundings and evaporate causing the palm to feel cool. "
            "After a hot sunny day, people sprinkle water on the roof or open ground because the "
            "large latent heat of vaporisation of water helps to cool the hot surface."
        ),
    ),
    SamplePassage(
        chunk_id="cbse-2026-g9-science:065",
        chapter="The Fundamental Unit of Life",
        heading="Mitochondria",
        page_start=65,
        page_end=65,
        text=(
            "Mitochondria are known as the powerhouses of the cell. Mitochondria have two "
            "membrane coverings. The outer membrane is porous while the inner membrane is deeply "
            "folded. These folds increase surface area for ATP-generating chemical reactions. The "
            "energy required for various chemical activities needed for life is released by "
            "mitochondria in the form of ATP (Adenosine triphopshate) molecules. ATP is known as "
            "the energy currency of the cell. The body uses energy stored in ATP for making new "
            "chemical compounds and for mechanical work. Mitochondria are strange organelles in "
            "the sense that they have their own DNA and ribosomes. Therefore, mitochondria are "
            "able to make some of their own proteins."
        ),
    ),
    SamplePassage(
        chunk_id="cbse-2026-g9-science:116",
        chapter="Force and Laws of Motion",
        heading="First Law of Motion",
        page_start=116,
        page_end=116,
        text=(
            "The first law of motion is stated as: An object remains in a state of rest or of "
            "uniform motion in a straight line unless compelled to change that state by an "
            "applied force. In other words, all objects resist a change in their state of motion. "
            "In a qualitative way, the tendency of undisturbed objects to stay at rest or to keep "
            "moving with the same velocity is called inertia. This is why, the first law of "
            "motion is also known as the law of inertia. Certain experiences that we come across "
            "while travelling in a motor car can be explained on the basis of the law of inertia. "
            "We tend to remain at rest with respect to the seat until the driver applies a "
            "braking force to stop the motorcar. With the application of brakes, the car slows "
            "down but our body tends to continue in the same state of motion because of its "
            "inertia."
        ),
    ),
    SamplePassage(
        chunk_id="cbse-2026-g9-science:118",
        chapter="Force and Laws of Motion",
        heading="Inertia and Mass",
        page_start=118,
        page_end=118,
        text=(
            "A force that is just enough to cause a small cart to pick up a large velocity will "
            "produce a negligible change in the motion of a train. This is because, in comparison "
            "to the cart the train has a much lesser tendency to change its state of motion. "
            "Accordingly, we say that the train has more inertia than the cart. Clearly, heavier "
            "or more massive objects offer larger inertia. Quantitatively, the inertia of an "
            "object is measured by its mass. We may thus relate inertia and mass as follows: "
            "Inertia is the natural tendency of an object to resist a change in its state of "
            "motion or of rest. The mass of an object is a measure of its inertia."
        ),
    ),
    SamplePassage(
        chunk_id="cbse-2026-g9-science:137",
        chapter="Gravitation",
        heading="Weight",
        page_start=137,
        page_end=137,
        text=(
            "We know that the earth attracts every object with a certain force and this force "
            "depends on the mass (m) of the object and the acceleration due to the gravity (g). "
            "The weight of an object is the force with which it is attracted towards the earth. "
            "We know that F = m × a, (10.13) that is, F = m × g. (10.14) The force of attraction "
            "of the earth on an object is known as the weight of the object. It is denoted by W. "
            "Substituting the same in Eq. (10.14), we have W = m × g (10.15) As the weight of an "
            "object is the force with which it is attracted towards the earth, the SI unit of "
            "weight is the same as that of force, that is, newton (N). The weight is a force "
            "acting vertically downwards; it has both magnitude and direction."
        ),
    ),
    SamplePassage(
        chunk_id="cbse-2026-g9-science:200",
        chapter="Natural Resources",
        heading="Ozone Layer",
        page_start=200,
        page_end=200,
        text=(
            "Elemental oxygen is normally found in the form of a diatomic molecule. However, in "
            "the upper reaches of the atmosphere, a molecule containing three atoms of oxygen is "
            "found. This would mean a formula of O3 and this is called ozone. Unlike the normal "
            "diatomic molecule of oxygen, ozone is poisonous and we are lucky that it is not "
            "stable nearer to the Earth’s surface. But it performs an essential function where "
            "it is found. It absorbs harmful radiations from the Sun. This prevents those harmful "
            "radiations from reaching the surface of the Earth where they may damage many forms "
            "of life. Recently it was discovered that this ozone layer was getting depleted. "
            "Various man-made compounds like CFCs (carbon compounds having both fluorine and "
            "chlorine which are very stable and not degraded by any biological process) were "
            "found to persist in the atmosphere. Once they reached the ozone layer, they would "
            "react with the ozone molecules. This resulted in a reduction of the ozone layer and "
            "recently they have discovered a hole in the ozone layer above the Antartica."
        ),
    ),
)
