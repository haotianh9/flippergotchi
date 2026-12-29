// Back clip for a sleeved Flipper Zero. Dimensions are millimetres.
// Print and inspect the clip on its broad C-shaped face.
// Profile coordinates here are [device short axis, distance behind back].
// Negative is GPIO. Positive is microSD. No attachment to the GPIO pins.

/* [Clip] */
// Use the width across both long edges, including the silicone cover.
sleeve_width = 43.8;
// Thickness at the bezel, including the sleeve. Do not include buttons.
sleeve_depth = 28.6;
// Positive values loosen the side fit. Change this in small steps.
jaw_relief = 0.0;
// Central strip must fit between the two GPIO socket groups.
band = 11.6;
bridge = 5.0;
bolt_pitch = 14.0;
bolt_clearance = 3.5;
head_diameter = 6.6;
head_recess = 2.4;

module clip_outline(){
    w=sleeve_width/2 + jaw_relief;
    d=sleeve_depth;
    // Hooks follow the two different bevels. Tips flare for removal.
    // The double mark in the outer face identifies the GPIO arm.
    pts=[
        [-w-2.0,2.4],[-w+0.6,bridge],[w-0.6,bridge],[w+2.0,2.4],
        [w+2.0,-10.7],[w+1.38,6.1-d],[w+0.85,4.4-d],
        [w-1.6,2.15-d],[w-3.45,2.15-d],[w-3.45,3.55-d],
        [w-1.2,4.92-d],[w-0.6,6.1-d],[w,-10.7],[w,-5.7],
        [w-2.95,0],[-w+5.25,0],[-w+0.1,-4.05],[-w,-10.7],
        [-w+0.6,6.1-d],[-w+0.94,5.08-d],
        [-w+3.03,1.78-d],[-w+2.3,0.38-d],[-w+1.25,0.38-d],
        [-w-0.92,4.1-d],[-w-1.42,5.9-d],[-w-2.0,-10.7]
    ];
    // Round external corners and relieve the two arm roots.
    offset(r=0.56,$fn=32) offset(delta=-0.56)
        offset(delta=-0.85) offset(r=0.85,$fn=40) polygon(pts);
}
// Horizontal print bores with a short 45-degree roof for the top layers.
module relieved_bore(d,h,span){
    translate([0,0,span/2]) rotate([-90,0,0]) linear_extrude(height=h)
        hull(){
            circle(d=d,$fn=48);
            translate([0,-0.636*d]) square([0.60,0.10],center=true);
        }
}
module print_clip(span=band, drill=true){
    difference(){
        union(){
            linear_extrude(height=span,convexity=6) clip_outline();
            // The twin raised ribs identify the GPIO side without thinning the spring.
            for(y=[-5.0,-7.0])
                translate([-sleeve_width/2-jaw_relief-1.94,y,0])
                    cylinder(d=0.90,h=span,$fn=24);
        }
        if(drill) for(s=[-1,1]) translate([s*bolt_pitch/2,-0.02,0]){
            relieved_bore(bolt_clearance,bridge+0.04,span);
            relieved_bore(head_diameter,head_recess+0.02,span);
        }
    }
}
module installed_clip(){
    // Convert printed [Y,Z,X] to assembly [X,Y,Z].
    multmatrix([[0,0,1,-band/2],[1,0,0,0],[0,1,0,0],[0,0,0,1]])
        print_clip();
}
