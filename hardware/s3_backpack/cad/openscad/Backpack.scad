// Flipper Zero + diymore ESP32-S3 N16R8, ASIN B0FKBPJRQC
// Open this file with clip.scad, snap_rail.stl and snap_socket.stl beside it.
// Original snap geometry by BDizzle / MisterBeaver. See ../../ATTRIBUTION.md.
// Coordinates before assembly: X spans the board, Y+ antenna, Y- USB,
// Z+ components. Parts are emitted in their printing orientation.

/* [Model] */
part = "assembly"; // [assembly,exploded,base,lid,clip,clip_sample,board_gauge,sma_gauge,depth_gauge]
// Enter the bare substrate length, excluding module overhang and USB shells.
pcb_length = 57; // [55:0.1:66]
pcb_width = 28;
pcb_thickness = 1.6;
// Space under board including connector body and wire bend.
under_board = 21; // [16:0.5:28]
gap_side = 0.45;
gap_end = 0.5;
// Nominal bulkhead clearance. Set to 0 for no SMA or coax eye.
sma_hole = 6.8; // [0:0.1:8]
// Clearance between skirt and tongue. Nominal source was 0.05.
skirt_gap = 0.10; // [0.05:0.025:0.175]
nut_flats = 5.85;
// Top plate grows outward. Skirt depth and internal clearance stay fixed.
roof = 3.2; // [1.6:0.2:4.8]
// Show envelope models in previews only (F5).
hardware_preview = true;

include <clip.scad>

/* [Hidden] */
eps=0.025;
$fn=48;
a=pcb_width/2+gap_side;
b=pcb_length/2+gap_end;
floor_t=2;
seat=floor_t+under_board;
board_top=seat+pcb_thickness;
seam=board_top-1.2;
cap_h=6.2+roof;
assembled_h=seam+cap_h;
tongue=1.25;
outer=2.5;
sma_x=-2.2;
sma_z=11.2;
post_x=7.0;
post_y=min(16.0,pcb_length/2-12);
clip_center=-0.85;
module rr(x,y,r){
    hull() for(i=[-1,1],j=[-1,1])
        translate([i*(x/2-r),j*(y/2-r)]) circle(r=r,$fn=32);
}
module slab(x,y,z0,z1,r){
    translate([0,0,z0]) linear_extrude(height=z1-z0) rr(x,y,r);
}
module box(x0,y0,z0,x1,y1,z1){
    translate([x0,y0,z0]) cube([x1-x0,y1-y0,z1-z0]);
}
module both_sides(){
    children();
    mirror([1,0,0]) children();
}

// Local snap profiles retain the native datum of the matched case halves.
// Rail includes 0.2 mm of backing. Socket is the negative, with 0.02 mm bias.
module bead_strip(){
    translate([a+tongue-15.4,0.875,seam-10.2])
        import("snap_rail.stl", convexity=14);
}
module socket_cut(){
    translate([a+tongue+skirt_gap-15.47,0.875,cap_h-6])
        import("snap_socket.stl", convexity=14);
}

module shell_stock(){
    union(){
        slab(2*a+3.8,2*b+4.4,0,seam-1.55,2.2);
        hull(){
            slab(2*a+3.8,2*b+4.4,seam-1.62,seam-1.60,2.2);
            slab(2*a+5,2*b+5,seam-1.0,seam-0.98,2.5);
        }
        slab(2*a+5,2*b+5,seam-1.0,seam,2.5);
        slab(2*a+2*tongue,2*b+2*tongue,seam-.1,seam+3.175,1.45);
    }
}
// Two cable exits face the GPIO groups on either side of the centre clip.
// 45 degree shoulders reduce unsupported span. Rounded outer corners.
module cable_exit(y0){
    translate([a-0.5,y0,0]) rotate([90,0,90]) linear_extrude(height=4)
        offset(r=0.8) polygon([[-6.2,3.8],[6.2,3.8],[6.2,8.2],
                              [2.4,12.0],[-2.4,12.0],[-6.2,8.2]]);
}
// Pass a 2.5 mm cable tie through this slot and its adjacent cable exit.
module tie_slot(y0){
    translate([a-0.5,y0,6.0]) rotate([90,0,90]) linear_extrude(height=4)
        rr(2.4,4.2,0.7);
}
module y_bore(x,y,z,d,len){
    translate([x,y,z]) rotate([-90,0,0]) cylinder(d=d,h=len,$fn=64);
}
module end_ports(){
    if(sma_hole>0){
        y_bore(sma_x,b-1,sma_z,sma_hole,5);
        // Return the miniature connector through this separate eye.
        hull() for(z=[13.0,15.0]) y_bore(8.7,b-1,z,6.2,5);
    }
}
module fasteners(){
    for(x=[-bolt_pitch/2,bolt_pitch/2]) translate([x,0,0]){
        difference(){
            cylinder(d=9.4,h=floor_t+3.6);
            translate([0,0,floor_t]) cylinder(d=nut_flats/cos(30),h=4,$fn=6);
        }
    }
}
module posts(){
    for(i=[-1,1],j=[-1,1]) translate([i*post_x,j*post_y,floor_t-.1]){
        cylinder(h=under_board+.1,d1=4.6,d2=3.6);
    }
}
module base(){
    difference(){
        union(){
            difference(){
                shell_stock();
                slab(2*a,2*b,floor_t,seam+4,0.42);
            }
            both_sides() bead_strip();
            posts();
            fasteners();
        }
        // Clear USB metal shells and plug mouldings. Keep corner stops.
        box(-12.4,-b-4,board_top-3.5,12.4,-b+0.4,seam+4);
        // Projecting PCB antenna and pigtail; two corner stops remain.
        box(-11.9,b-0.4,board_top-0.85,11.9,b+4,seam+4);
        for(j=[-1,1]){
            cable_exit(j*(b-11.0));
            tie_slot(j*(b-21.4));
        }
        end_ports();
        for(x=[-bolt_pitch/2,bolt_pitch/2])
            translate([x,0,-eps]) cylinder(h=floor_t+2*eps,d=bolt_clearance);
    }
}
module lid(){
    lip=tongue+skirt_gap;
    difference(){
        union(){
            difference(){
                hull(){
                    slab(2*a+4,2*b+4,0,.03,2.0);
                    slab(2*a+5,2*b+5,.50,cap_h,2.5);
                }
                slab(2*(a+lip),2*(b+lip),roof,cap_h+eps,1.5);
            }
            // Flat lands over the two rows of header tails for optional
            // non-conductive pads. 3.4 mm clearance above the PCB.
            for(i=[-1,1],j=[-1,1]) translate([i*12.7,j*post_y,0])
                slab(3.4,7.0,roof-.08,cap_h-4.6,.65);
        }
        both_sides() socket_cut();
        // One opening serves both button/LED layouts in the listing.
        translate([0,-2.5,0]) slab(21.3,23.8,-eps,cap_h+eps,2.25);
        // Open saddle over RF connector and antenna. Keep a transverse rib.
        translate([0,b-4.1,0]) slab(23.8,22,-eps,cap_h+eps,1.7);
        // Continuous opening for two adjacent USB-C plugs.
        translate([0,-b-1,0]) slab(24.8,7.6,-eps,cap_h+eps,1.2);
        // Vent slots in the bridge over the regulator.
        for(k=[-1,0,1]) translate([6.2*k,(-14.4-b+2.8)/2,0])
            slab(2.4,b-21.4,-eps,roof+.1,1.15);
    }
}
module depth_gauge(){
    // Hold the wider foot against the PCB underside, beside a plugged header.
    // The triangular notch shows the nominal plug drop. Tip shows the floor.
    difference(){
        linear_extrude(height=2) polygon([[0,0],[12,0],[12,-3],[6,-3],
                                        [6,-under_board],[0,-under_board]]);
        translate([0,-16.5,-eps]) linear_extrude(height=2+2*eps)
            polygon([[-.1,-1.2],[2.5,0],[-.1,1.2]]);
    }
}
module board_gauge(){
    // Same corner stops and internal clearance; bottom open for headers.
    difference(){
        slab(2*a+3.6,2*b+3.6,0,3.4,2.0);
        slab(2*a,2*b,-eps,3.5,.42);
        box(-12.4,-b-3,1.2,12.4,-b+1,4);
        box(-11.9,b-1,1.2,11.9,b+3,4);
    }
}
module sma_gauge(){
    difference(){
        slab(19,5.2,0,17,0.4);
        box(-10,-2.7,2,10,0.4,18);
        y_bore(0,-1,9.3,sma_hole>0?sma_hole:6.8,5);
    }
}
module board_ref(){
    color([0.11,.20,.21]) slab(pcb_width,pcb_length,seat,board_top,.3);
    for(i=[-1,1]){
        color("#292F36") translate([i*12.7,0,seat-1.25])
            cube([2.50,55.88,2.50],center=true);
        for(k=[-10.5:1:10.5]) color("#DDA73B")
            translate([i*12.7,k*2.54,seat-3.5]) cube([.64,.64,10.2],center=true);
        color("silver") translate([i*5.25,-pcb_length/2+3.1,board_top+1.6])
            cube([9.1,7.4,3.2],center=true);
    }
    for(y=[0,5.25]) translate([5.4,y,board_top]){
        color("silver") slab(5.2,3.3,0,1.3,0.4);
        color("#1C2123") translate([0,0,1.2]) cylinder(h=1,d=2.4);
    }
    color("#F3F4EC") translate([-5.1,-10,board_top]) slab(5,5,0,1.6,0.4);
    color("#293439") translate([0,pcb_length/2-6,board_top+.45])
        cube([18,24,0.9],center=true);
    color("silver") translate([0,pcb_length/2-10,board_top+2])
        cube([17,16,2.2],center=true);
}
module fittings(){
    if(sma_hole>0){
        color("#D3A14B") {
            y_bore(sma_x,b-7,sma_z,5.3,17);
            translate([sma_x,b+2.2,sma_z]) rotate([-90,0,0])
                cylinder(d=9.4,h=2.2,$fn=6);
            y_bore(6.5,pcb_length/2-2.4,board_top+2.2,2.4,2.4);
        }
        color("#333A40") {
            y_bore(sma_x,b+6,sma_z,9.5,16);
            translate([sma_x,b+19,sma_z]) rotate([-43,0,0])
                cylinder(d1=9,d2=6,h=67);
        }
    }
    for(i=[-1,1]){
        color("#717579") translate([i*bolt_pitch/2,0,-bridge+head_recess])
            cylinder(h=8,d=3);
        color("silver") translate([i*bolt_pitch/2,0,floor_t])
            cylinder(d=5.5/cos(30),h=2.4,$fn=6);
    }
}
// A schematic sleeve only. It never becomes part of a printed export.
module sleeve_ref(){
    w=sleeve_width/2;
    d=sleeve_depth;
    multmatrix([[0,0,1,-52],[1,0,0,0],[0,1,0,0],[0,0,0,1]])
        linear_extrude(height=104)
            offset(r=2) offset(delta=-2)
                polygon([[-w+7.5,0],[w-4,0],[w,-6],[w,-11],
                         [w-.8,5-d],[w-9,-d],[-w+4,-d],
                         [-w+.8,5-d],[-w,-11],[-w,-5.7]]);
}
module assembly(dz=0){
    translate([clip_center,0,0]){
        color("#179F97") installed_clip();
        translate([0,0,bridge+dz]) rotate([0,0,-90]){
            color("#294551") base();
            if(hardware_preview){
                %translate([0,0,dz]) board_ref();
                %fittings();
            }
            color("#DCE4E3") translate([0,0,assembled_h+2*dz]) rotate([0,180,0]) lid();
        }
    }
    if(hardware_preview) %color([0.5,0.56,0.61,0.4])
        sleeve_ref();
}
if(part=="base") base();
else if(part=="lid") lid();
else if(part=="clip") print_clip();
else if(part=="clip_sample") print_clip(3.6,false);
else if(part=="board_gauge") board_gauge();
else if(part=="depth_gauge") depth_gauge();
else if(part=="sma_gauge") sma_gauge();
else if(part=="exploded") assembly(12);
else assembly();
