set -e
cd /d/Mithun_Files/Hernandez_Fig1_network/v2; G=../v2_geometry; F=final3/Hernandez_Fig1_v2_fine
python make_mvcad.py final3/Hernandez_Fig1_v2.mvcad | head -1
node ../../MVCAD/scripts/network.mjs build final3/Hernandez_Fig1_v2.mvcad $F --size 0.38 --surf --inp --dat | tail -1
python check.py $F; python check_dat.py $F.dat $F.surf | tail -1
cp final3/Hernandez_Fig1_v2.mvcad final/; mv -f $F.surf final/; cp ${F}_openings.csv final/
node ../../MVCAD/scripts/network.mjs build final/Hernandez_Fig1_v2.mvcad final3/coarse --size 1.1 --dat | tail -1
node ../../MVCAD/scripts/network.mjs convert final/Hernandez_Fig1_v2.mvcad final3/plain.mvcad --json; python table.py | head -1
mv -f $F.inp $G/BG1-2_Mesh; mv -f $F.dat $G/MyGeom.dat; mv -f final3/coarse.dat $G/MyGeom_coarse.dat; cp final/Hernandez_Fig1_v2.mvcad $G/; cp final3/plain.mvcad $G/Hernandez_Fig1_v2_plain.mvcad; cp final/Hernandez_Fig1_v2_fine_openings.csv $G/Hernandez_Fig1_v2_openings.csv; cp final/diameters_v1_v2.csv $G/
cd flow; python net.py; python keep_p.py ../work/before_238/pressureBC_InputDeck.csv | tail -4 | cut -c1-600; python decks.py; cp decks/*.csv ../$G/; cd ..
python deck_vs_inp.py; python margins.py
cd post; python write.py | tail -4; cp ../$G/{post_input3d.dat11,Branch_InputDeck.csv,BG1-2_CentMesh} codetest/; python wall.py | tail -n +8 | head -6; python fit.py | tail -3
python av_prep.py ../final/Hernandez_Fig1_v2_fine.surf | head -2; python av.py; cd ../compare; ls -la ../$G/comparison_images
for s in make.py raw_make.py solid.py raw3d_final.py; do echo "-- $s"; python $s | tail -3; done
cd ..; python orient.py $G/BG1-2_Mesh; echo ALLDONE
